import importlib.util
import pathlib
from datetime import date, datetime
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "market_data"


def load(name):
    spec = importlib.util.spec_from_file_location(f"md_{name}", ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


md = load("main")
login = load("login")

STOCK = {"ISIN_NUMBER": "INE467B01029", "SYMBOL": "TCS", "NAME_OF_COMPANY": "Tata Consultancy Services Limited",
         "KITE_TRADINGSYMBOL": "TCS", "KITE_INSTRUMENT_TOKEN": 2953217,
         "SYMBOL_CHANGED": False, "PREVIOUS_SYMBOL": None, "COMPANY_NAME_CHANGED": False,
         "PREVIOUS_COMPANY_NAME": None, "KITE_TOKEN_CHANGED": False, "PREVIOUS_KITE_TOKEN": None}


def test_candle_rows_match_columns():
    rows = md.candle_rows(STOCK, [["2026-12-08T00:00:00+0530", 1, 2, 0.5, 1.5, 1000, 0]],
                          datetime(2026, 12, 8, 17, 0))
    assert rows[0]["TRADE_DATE"] == date(2026, 12, 8) and rows[0]["CLOSE"] == 1.5
    assert list(rows[0]) == [c for c, _, _ in md.DAILY_COLUMNS]


def test_fetch_window_normal_and_backfill():
    end = date(2026, 12, 8)
    assert md.fetch_window(end, None, False) == (date(2026, 11, 28), end)
    assert md.fetch_window(end, None, True) == (date(2020, 1, 1), end)
    assert md.fetch_window(end, date(2026, 12, 5), True) == (date(2026, 12, 6), end)
    assert md.fetch_window(end, end, True) is None  # already up to date


def test_date_chunks_respect_kite_limit():
    parts = list(md.date_chunks(date(2020, 1, 1), date(2026, 12, 8)))
    assert len(parts) == 2 and parts[0][0] == date(2020, 1, 1) and parts[-1][1] == date(2026, 12, 8)
    assert all((b - a).days < 2000 for a, b in parts)


def test_last_complete_day_waits_for_4pm():
    assert md.last_complete_day(datetime(2026, 12, 9, 15, 59)) == date(2026, 12, 8)
    assert md.last_complete_day(datetime(2026, 12, 9, 16, 0)) == date(2026, 12, 9)


def test_snapshot_rows_with_depth():
    q = {"NSE:TCS": {"timestamp": "2026-12-09 09:30:01", "last_trade_time": "2026-12-09 09:30:00",
                     "last_price": 4000.5, "last_quantity": 3, "volume": 10000, "average_price": 3990,
                     "buy_quantity": 500, "sell_quantity": 700, "net_change": 10,
                     "upper_circuit_limit": 4400, "lower_circuit_limit": 3600, "oi": 0,
                     "ohlc": {"open": 3980, "high": 4010, "low": 3970, "close": 3990},
                     "depth": {"buy": [{"price": 4000, "quantity": 5, "orders": 2}], "sell": []}}}
    rows = md.snapshot_rows([STOCK, {**STOCK, "KITE_TRADINGSYMBOL": "MISSING"}], q,
                            date(2026, 12, 9), "09:30", datetime(2026, 12, 9, 9, 30, 5))
    assert len(rows) == 1
    r = rows[0]
    assert r["PREV_CLOSE"] == 3990 and r["BID_1_PRICE"] == 4000 and r["BID_2_PRICE"] is None
    assert r["ASK_1_QTY"] is None and r["LAST_TRADE_TIME"] == datetime(2026, 12, 9, 9, 30)
    assert list(r) == [c for c, _, _ in md.SNAP_COLUMNS]


def test_run_daily_test_mode_flow():
    kite = mock.MagicMock()
    kite.daily_candles.return_value = [["2026-12-08T00:00:00+0530", 1, 2, 0.5, 1.5, 1000]]
    client = mock.MagicMock()
    with mock.patch.object(md, "load_stocks", return_value=[STOCK]) as ls, \
         mock.patch.object(md, "append_new_only", return_value=1) as ap, \
         mock.patch.object(md, "refresh_daily_today") as rt, \
         mock.patch.object(md, "ensure_tables"):
        msg = md.run_daily(date(2026, 12, 8), ["TCS"], kite=kite, client=client)
    ls.assert_called_once_with(client, ["TCS"])
    assert kite.daily_candles.call_args[0] == (2953217, date(2026, 11, 28), date(2026, 12, 8))
    assert ap.call_args[0][4] == ["TRADE_DATE", "ISIN_NUMBER"] and rt.called
    assert "1 new rows" in msg


def test_snapshot_rejects_unknown_slot():
    import pytest
    with pytest.raises(ValueError):
        md.run_snapshot("10:00", kite=mock.MagicMock(), client=mock.MagicMock())


def test_login_helpers():
    assert login.request_token_from("https://x.example/cb?action=login&request_token=abc123&status=success") == "abc123"
    assert login.request_token_from("abc123") == "abc123"
    assert len(login.checksum("k", "r", "s")) == 64
