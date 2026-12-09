"""Tests that run without Kite or BigQuery, using stand-ins.   python -m pytest -q"""
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.kite_fetch import KiteLoginNeeded, candles_to_frame, date_chunks  # noqa: E402
from pipeline.sync import IST, find_adjustment, last_complete_day, run_daily  # noqa: E402


def test_date_chunks_respects_2000_day_limit():
    chunks = list(date_chunks(date(2015, 1, 1), date(2026, 12, 9)))
    assert chunks[0][0] == date(2015, 1, 1) and chunks[-1][1] == date(2026, 12, 9)
    for (s, e), nxt in zip(chunks, chunks[1:] + [None]):
        assert (e - s).days + 1 <= 1999
        if nxt:
            assert nxt[0] == e + timedelta(days=1)


def test_last_complete_day():
    assert last_complete_day(datetime(2026, 12, 9, 15, 0, tzinfo=IST)) == date(2026, 12, 8)
    assert last_complete_day(datetime(2026, 12, 9, 16, 30, tzinfo=IST)) == date(2026, 12, 9)


def test_find_adjustment_spots_a_split():
    new = pd.DataFrame({"trade_date": [date(2026, 12, 1)], "close": [500.0]})
    assert find_adjustment("X", new, {("X", date(2026, 12, 1)): 1000.0}, 0.01)["ratio"] == 0.5
    assert find_adjustment("X", new, {("X", date(2026, 12, 1)): 501.0}, 0.01) is None


# ---------------- stand-ins for Kite and BigQuery ----------------

def fake_candles(start, end, scale=1.0):
    rows, d = [], start
    while d <= end:
        if d.weekday() < 5:
            rows.append({"date": datetime(d.year, d.month, d.day, tzinfo=IST), "open": 100 * scale,
                         "high": 110 * scale, "low": 90 * scale, "close": 105 * scale, "volume": 1000})
        d += timedelta(days=1)
    return candles_to_frame(rows)


class FakeFetcher:
    def __init__(self):
        self.calls, self.scale, self.broken, self.expire_after = [], {}, set(), None

    def check_session(self):
        return "AB1234"

    def nse_instruments(self):
        return pd.DataFrame({"instrument_token": [1, 2, 3, 4, 50], "exchange_token": ["1", "2", "3", "4", "50"],
                             "symbol": ["TCS", "INFY", "ITC", "ABC-BE", "NIFTY 50"],
                             "name": ["T", "I", "C", "A", "NIFTY 50"], "exchange": "NSE",
                             "segment": ["NSE", "NSE", "NSE", "NSE", "INDICES"], "instrument_type": "EQ",
                             "tick_size": 0.05, "lot_size": 1})

    def quotes(self, symbols):
        return [{"symbol": s, "instrument_token": 1, "last_price": 100.0, "average_price": 99.5,
                 "ohlc": {"open": 98, "high": 101, "low": 97, "close": 96},
                 "upper_circuit_limit": 115.0, "lower_circuit_limit": 85.0, "timestamp": "2026-12-08 15:59:59"}
                for s in symbols]

    def daily_candles(self, token, start, end):
        if self.expire_after is not None and len(self.calls) >= self.expire_after:
            raise KiteLoginNeeded("expired")
        self.calls.append((token, start, end))
        if token in self.broken:
            raise RuntimeError("Kite hiccup")
        return fake_candles(start, end, self.scale.get(token, 1.0))

    def portfolio(self):
        return {"holdings": [{"tradingsymbol": "TCS", "quantity": 5, "average_price": 3000.0, "last_price": 3100.0}],
                "positions": [], "orders": [], "trades": [
                    {"trade_id": 1, "order_id": 9, "tradingsymbol": "ITC", "transaction_type": "BUY",
                     "quantity": 10, "average_price": 400.0, "fill_timestamp": "2026-12-08 10:15:00"}]}


class FakeStore:
    """Behaves like BigQueryStore, kept in memory."""
    def __init__(self):
        self.prices, self.status, self.runs = {}, {}, {}
        self.history, self.errors, self.adjustments, self.portfolio = [], [], [], {}

    def abandon_stale_runs(self):
        for r in self.runs.values():
            if r["status"] == "running":
                r["status"] = "abandoned"

    def start_run(self, run_id, job):
        self.runs[run_id] = {"status": "running"}

    def finish_run(self, run_id, status, *counts):
        self.runs[run_id] = {"status": status, "counts": counts}

    def save_instruments(self, df, snap, run_id): self.instruments = df
    def save_universe(self, df, snap, run_id, name):
        if name == "INDICES":
            self.indices = df
        else:
            self.universe = df

    def watermarks(self):
        return {s: v["last_date"] for s, v in self.status.items() if v["last_date"]}

    def recent_closes(self, since):
        return {k: v["close"] for k, v in self.prices.items() if k[1] >= since}

    def write_batch(self, run_id, batch_id, candles, replace, history):
        for s in replace:
            self.prices = {k: v for k, v in self.prices.items() if k[0] != s}
        for r in candles.to_dict("records"):
            self.prices[(r["symbol"], r["trade_date"])] = r
        for h in history.to_dict("records"):
            self.history.append(h)
            cur = self.status.setdefault(h["symbol"], {"last_date": None, "fails": 0})
            if h["status"] == "success":
                cur["last_date"] = max(filter(None, [cur["last_date"], h["last_date"]]), default=None)
                cur["fails"] = 0
            else:
                cur["fails"] += 1
        return len(candles)

    def save_quotes(self, df, snap):
        self.quotes = df
        return len(df)

    def copy_nse_log(self, source):
        self.nse_copied = True
        return 2600

    def build_master(self):
        self.master_built = True

    def master_universe(self):
        return pd.DataFrame({"symbol": ["TCS", "ITC"], "instrument_token": [1, 3], "name": ["T", "C"],
                             "industry": None, "universe_name": "MASTER", "isin": ["INE467B01029", "INE154A01025"]})

    def update_coverage(self, day):
        self.coverage_day = day
        return {"status": "OK", "prices_received": len({k[0] for k in self.prices if k[1] == day})}

    def log_errors(self, rows): self.errors += rows
    def log_adjustments(self, rows): self.adjustments += rows
    def save_portfolio(self, frames, snap):
        self.portfolio = frames
        return {k: len(v) for k, v in frames.items()}


@dataclass
class S:
    universe_file: str = "ALL"
    universe_name: str = "TEST"
    history_years: int = 4
    overlap_days: int = 10
    adjustment_tolerance: float = 0.01
    batch_size: int = 2
    index_list: str = "ALL"
    steps: tuple = ("nse", "instruments", "candles", "indices", "quotes", "portfolio", "coverage")
    nse_source_table: str = "p.d.stocks_nsedownload_log"


DAY1 = datetime(2026, 12, 8, 17, 0, tzinfo=IST)


def test_first_run_then_daily_then_split():
    f, st, s = FakeFetcher(), FakeStore(), S()
    r = run_daily(s, f, st, now_ist=DAY1)
    assert set(st.universe["symbol"]) == {"TCS", "INFY", "ITC"}      # ABC-BE (non-EQ series) excluded
    assert r.status == "success" and r.ok == 4                         # 3 stocks + NIFTY 50
    assert list(st.indices["symbol"]) == ["NIFTY 50"]
    assert ("NIFTY 50", date(2026, 12, 8)) in st.prices
    assert len(st.quotes) == 3 and st.quotes["upper_circuit_limit"].iloc[0] == 115.0
    assert f.calls[0][1] == date(2022, 12, 8)                          # 4 years of history
    assert {h["action"] for h in st.history} == {"initial"}
    assert len(st.portfolio["holdings_snapshot"]) == 1 and len(st.portfolio["trades_daily"]) == 1
    n = len(st.prices)

    run_daily(s, f, st, now_ist=DAY1)                                  # same day again: no duplicates
    assert len(st.prices) == n

    f.calls.clear()
    run_daily(s, f, st, now_ist=DAY1 + timedelta(days=1))              # next day: short window only
    assert all((e - b).days <= 11 for _, b, e in f.calls)
    assert ("TCS", date(2026, 12, 9)) in st.prices

    f.scale[1] = 0.5                                                   # TCS 1:1 bonus
    r = run_daily(s, f, st, now_ist=DAY1 + timedelta(days=2))
    assert r.refreshed == ["TCS"]
    assert st.prices[("TCS", date(2023, 6, 1))]["close"] == 52.5
    assert st.prices[("INFY", date(2023, 6, 1))]["close"] == 105
    assert st.adjustments[0]["symbol"] == "TCS"


def test_failed_stock_is_logged_and_retried_next_run():
    f, st, s = FakeFetcher(), FakeStore(), S()
    f.broken = {2}
    r = run_daily(s, f, st, now_ist=DAY1)
    assert r.status == "partial" and r.failed == ["INFY"]
    assert st.status["INFY"]["fails"] == 1 and st.errors[0]["symbol"] == "INFY"
    f.broken = set()
    r = run_daily(s, f, st, now_ist=DAY1 + timedelta(days=1))
    assert r.status == "success"
    assert [h["action"] for h in st.history if h["symbol"] == "INFY"][-1] == "initial"   # full history retried
    assert st.status["INFY"]["fails"] == 0


def test_stopped_run_resumes_from_checkpoint():
    f, st, s = FakeFetcher(), FakeStore(), S()
    f.expire_after = 2                                                 # login expires after 2 stocks
    r = run_daily(s, f, st, now_ist=DAY1)
    assert r.status == "failed"
    assert set(st.watermarks()) == {"TCS", "INFY"}                     # first batch was saved
    f.expire_after, f.calls = None, []
    run_daily(s, f, st, now_ist=DAY1)
    first_pull = {tok: start for tok, start, _ in f.calls}
    assert first_pull[3] == date(2022, 12, 8)                          # ITC: still needs full history
    assert first_pull[1] > date(2026, 11, 1)                           # TCS: only the overlap window


def test_only_one_step():
    f, st, s = FakeFetcher(), FakeStore(), S()
    r = run_daily(s, f, st, steps=["instruments"], now_ist=DAY1)
    assert r.status == "success" and f.calls == [] and not st.prices          # master data only
    run_daily(s, f, st, steps=["indices"], now_ist=DAY1)
    assert {k[0] for k in st.prices} == {"NIFTY 50"}                           # then just the indices


def test_master_universe_carries_isin_and_coverage_runs():
    f, st, s = FakeFetcher(), FakeStore(), S(universe_file="MASTER")
    r = run_daily(s, f, st, now_ist=DAY1)
    assert st.nse_copied and st.master_built
    assert set(st.universe["symbol"]) == {"TCS", "ITC"}
    assert st.prices[("TCS", date(2026, 12, 8))]["isin"] == "INE467B01029"
    assert st.prices[("NIFTY 50", date(2026, 12, 8))]["isin"] is None
    assert st.coverage_day == date(2026, 12, 8) and r.coverage["status"] == "OK"
    assert r.status == "success"
