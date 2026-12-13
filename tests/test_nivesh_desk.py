"""Checks on made-up data: no Google or Kite calls. Run: python -m pytest -q tests/test_nivesh_desk.py"""
import gzip
import json
import os
from datetime import date, datetime, timedelta

import pyarrow as pa
import pytest

os.environ["PORTAL_PASSCODE"] = "test-pass"
os.environ["PORTAL_SESSION_KEY"] = "test-session-key"
os.environ["LOCAL_TEST"] = "1"
import importlib.util, pathlib  # noqa: E402
spec = importlib.util.spec_from_file_location("nivesh_desk_main", pathlib.Path(__file__).resolve().parents[1] / "nivesh_desk" / "main.py")
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)


def make_table(stocks, end=date(2026, 12, 10), n=300):
    rows = []
    for isin, sym, start_px, step, stop_early in stocks:
        days = [end - timedelta(days=i) for i in range(n)][::-1]
        if stop_early:
            days = days[:-30]
        px = start_px
        for i, d in enumerate(days):
            px = px * (1 + step * (1 if i % 3 else -0.5))
            rows.append({"isin": isin, "sym": sym, "name": sym + " Ltd", "d": d, "o": px * 0.99, "h": px * 1.01,
                         "l": px * 0.98, "c": px, "v": 1000 + i, "dp": 50.0 if i % 2 else None,
                         "series": "EQ", "ks": sym})
    rows.sort(key=lambda r: (r["isin"], r["d"]))
    return pa.Table.from_pylist(rows)


@pytest.fixture()
def data():
    md = main.MarketData(loader=lambda: make_table([
        ("INE001", "AAA", 100, 0.002, False), ("INE002", "BBB", 50, -0.001, False), ("INE003", "OLD", 10, 0, True)]),
        modified=lambda: "v1", sectors=lambda: {"AAA": {"sec": "Information Technology", "ix": ["N50", "N500"]}})
    md.ensure()
    return md


def test_build_skips_stocks_that_stopped_trading(data):
    syms = [s["s"] for s in data.market_json["stocks"]]
    assert syms == ["AAA", "BBB"]
    assert data.as_of == "2026-12-10"


def test_stock_numbers(data):
    a = next(s for s in data.market_json["stocks"] if s["s"] == "AAA")
    assert a["c"] > a["p"] or a["c"] < a["p"]
    assert len(a["cl"]) == 22 and a["cl"][-1] == a["c"]
    st = a["st"]
    assert st["r1y"] > 0 and 0 <= st["rsi"] <= 100 and st["hi52"] >= a["c"] * 0.98
    assert st["deliv"] == 50.0 and st["days"] == 300
    hist = json.loads(gzip.decompress(data.by_sym["AAA"]["hist"]))
    assert len(hist["d"]) == 300 and hist["d"][-1] == "2026-12-10" and hist["dp"][0] is None


def test_rebuilds_only_when_table_changes(data):
    calls = []
    data._loader = lambda: calls.append(1) or make_table([("INE001", "AAA", 100, 0.001, False)])
    data.checked = 0
    data.ensure()
    assert calls == []                        # same version, no rebuild
    data._modified, data.checked = (lambda: "v2"), 0
    data.ensure()
    assert calls == [1] and [s["s"] for s in data.market_json["stocks"]] == ["AAA"]


def test_indicators():
    assert main.sma([1, 2, 3, 4], 2) == 3.5
    assert main.rsi(list(range(1, 30))) == 100.0
    assert main.ret([100, 110], 5) == pytest.approx(10)


def test_market_hours():
    ist = main.IST
    assert main.market_open(datetime(2026, 12, 14, 10, 0, tzinfo=ist))      # Monday
    assert not main.market_open(datetime(2026, 12, 13, 10, 0, tzinfo=ist))  # Sunday
    assert not main.market_open(datetime(2026, 12, 14, 16, 0, tzinfo=ist))


def test_passcode_gate(data, monkeypatch):
    monkeypatch.setattr(main, "DATA", data)
    main._fails.clear()
    client = main.app.test_client()
    assert client.get("/api/market").status_code == 401
    assert client.get("/").status_code == 302
    assert "not right" in client.post("/login", data={"code": "nope"}).get_data(as_text=True)
    assert client.post("/login", data={"code": "test-pass"}).status_code == 302
    r = client.get("/api/market")
    assert r.status_code == 200 and r.get_json()["count"] == 2
    r = client.get("/api/history/aaa", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip" and json.loads(gzip.decompress(r.data))["c"]
    assert client.get("/api/history/zzz").status_code == 404
    assert b"Nivesh Desk" in client.get("/").data


class FakeKite:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def get(self, path, params):
        self.calls += 1
        if self.fail:
            raise PermissionError
        out = {}
        for _, name in params:
            out[name] = {"instrument_token": 7, "last_price": 101.5, "volume": 99,
                         "ohlc": {"open": 100, "high": 102, "low": 99, "close": 100}}
        return out


def test_live_quotes(data, monkeypatch):
    monkeypatch.setattr(main.Live, "PAUSE", 0)
    live = main.Live(kite=FakeKite(), data=data)
    p = live.get()
    assert p["ok"] and p["q"]["AAA"][:2] == [101.5, 100] and p["q"]["AAA"][5] == 99
    assert set(p["ix"]) == {"nifty50", "sensex", "niftybank", "niftyit", "midcap", "vix"}
    assert live.tokens["nifty50"] == 7


def test_live_needs_login(data):
    live = main.Live(kite=FakeKite(fail=True), data=data)
    assert live.get()["reason"] == "login"


def test_sectors_from_nse_lists(data):
    a = next(s for s in data.market_json["stocks"] if s["s"] == "AAA")
    b = next(s for s in data.market_json["stocks"] if s["s"] == "BBB")
    assert a["sec"] == "Information Technology" and a["ix"] == ["N50", "N500"] and b["sec"] == ""


def test_parse_nse_csv(monkeypatch):
    csv_text = "\ufeffCompany Name,Industry,Symbol,Series,ISIN Code\nTata Consultancy,Information Technology,TCS,EQ,INE467B01029\n"
    monkeypatch.setitem(main._sector_cache, "at", 0)
    m = main.sector_map(fetch=lambda name: csv_text if name == "ind_nifty50list.csv" else "Company Name,Industry,Symbol\n")
    assert m == {"TCS": {"sec": "Information Technology", "ix": ["N50"]}}


def test_sector_from_own_table_wins_over_nse_lists():
    t = make_table([("INE001", "AAA", 100, 0.002, False), ("INE002", "BBB", 50, -0.001, False)])
    n = t.num_rows
    secs = ["Capital Goods" if s == "AAA" else None for s in t.column("sym").to_pylist()]
    t = t.append_column("sec", pa.array(secs, pa.string())).append_column("ind", pa.array([None] * n, pa.string()))
    md = main.MarketData(loader=lambda: t, modified=lambda: "v1",
                         sectors=lambda: {"AAA": {"sec": "Information Technology", "ix": ["N50"]},
                                          "BBB": {"sec": "Healthcare", "ix": []}})
    md.ensure()
    by = {s["s"]: s for s in md.market_json["stocks"]}
    assert by["AAA"]["sec"] == "Capital Goods" and by["AAA"]["ix"] == ["N50"]
    assert by["BBB"]["sec"] == "Healthcare"          # no row in your table: NSE list is the backup


def test_swing_levels_leave_out_the_latest_day():
    c = [100.0] * 30 + [110.0]
    h = [101.0] * 30 + [111.0]
    l = [99.0] * 30 + [105.0]
    st = main.stock_stats(c, h, l, [1000] * 31, [50.0] * 31)
    assert st["hi20p"] == 101.0 and st["hi20"] == 111.0 and st["lo20p"] == 99.0 and st["hi52p"] == 101.0
    assert st["atr"] > 0 and st["atrPct"] == pytest.approx(st["atr"] / 110 * 100, abs=0.01)


def test_google_sign_in_only_lets_in_allowed_accounts(data, monkeypatch):
    monkeypatch.setattr(main, "DATA", data)
    monkeypatch.setattr(main, "GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(main, "ALLOWED_EMAILS", {"me@gmail.com"})
    main._fails.clear()
    claims = {}
    monkeypatch.setattr(main, "verify_google_token", lambda token: claims[token])
    claims.update(bad={"email": "other@gmail.com", "email_verified": True},
                  unverified={"email": "me@gmail.com", "email_verified": False},
                  good={"email": "Me@gmail.com", "email_verified": True})
    client = main.app.test_client()
    assert b"accounts.google.com/gsi/client" in client.get("/login").data
    # The passcode does nothing once Google sign-in is on.
    client.post("/login", data={"code": "test-pass"})
    assert client.get("/api/market").status_code == 401
    assert client.post("/auth/google", data={"credential": "good"}).status_code == 400   # not JSON
    assert client.post("/auth/google", json={"credential": "bad"}).status_code == 403
    assert client.post("/auth/google", json={"credential": "unverified"}).status_code == 403
    assert client.get("/api/market").status_code == 401
    assert client.post("/auth/google", json={"credential": "good"}).status_code == 200
    assert client.get("/api/market").status_code == 200
    assert client.get("/api/status").get_json()["user"] == "me@gmail.com"
    monkeypatch.setattr(main, "ALLOWED_EMAILS", {"someone-else@gmail.com"})   # taken off the list
    assert client.get("/api/market").status_code == 401
    assert client.get("/logout").headers["Location"].endswith("/login?out=1")
