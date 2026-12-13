import importlib.util
import pathlib
from datetime import date, datetime
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "market_data"
spec = importlib.util.spec_from_file_location("md_intraday", ROOT / "intraday.py")
it = importlib.util.module_from_spec(spec)
spec.loader.exec_module(it)

STOCK = {"ISIN_NUMBER": "INE467B01029", "SYMBOL": "TCS", "NAME_OF_COMPANY": "TCS Ltd",
         "KITE_TRADINGSYMBOL": "TCS", "KITE_INSTRUMENT_TOKEN": 2953217}
NOW = datetime(2026, 12, 9, 10, 15, 20)


def candle(t, o=100.0, h=101.0, low=99.0, c=100.5, v=10):
    return [f"2026-12-09T{t}:00+0530", o, h, low, c, v]


def test_minute_rows_keep_market_hours_and_finished_minutes():
    got = it.minute_rows(STOCK, [candle("09:14"), candle("09:15"), candle("10:14"),
                                 candle("10:15"), candle("15:30")], NOW, NOW.replace(second=0))
    assert [r["CANDLE_TIME"].strftime("%H:%M") for r in got] == ["09:15", "10:14"]
    assert list(got[0]) == [c for c, _, _ in it.MIN_COLUMNS]
    assert got[0]["TRADE_DATE"] == date(2026, 12, 9) and got[0]["CANDLE_SOURCE"] == "KITE_OFFICIAL"


def test_minute_candles_split_into_60_day_calls():
    k = it.PacedKite("k", "t", session=mock.MagicMock())
    with mock.patch.object(it.md.Kite, "_get", return_value={"candles": []}) as g:
        k.minute_candles(1, datetime(2025, 12, 9), datetime(2026, 12, 8, 23, 59, 59))
    spans = [(c[0][1]["from"], c[0][1]["to"]) for c in g.call_args_list]
    assert len(spans) == 7 and spans[0][0] == "2025-12-09 00:00:00" and spans[-1][1] == "2026-12-08 23:59:59"
    for a, b in spans:
        assert (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days < 60


def test_pull_replaces_today_rows_and_skips_holidays():
    assert "not an NSE trading day" in it.run_pull(now=datetime(2026, 12, 25, 10, 15))
    assert "not opened" in it.run_pull(now=datetime(2026, 12, 9, 9, 10))
    kite = mock.MagicMock()
    kite.minute_candles.return_value = [candle("09:15"), candle("10:15")]
    with mock.patch.object(it.md, "load_stocks", return_value=[STOCK]), \
         mock.patch.object(it, "ensure_tables"), mock.patch.object(it, "replace_today") as rep:
        msg = it.run_pull(kite=kite, client=mock.MagicMock(), now=NOW)
    rows, day = rep.call_args[0][1], rep.call_args[0][2]
    assert day == date(2026, 12, 9) and len(rows) == 1          # 10:15 is still in progress
    start, end = kite.minute_candles.call_args[0][1:]
    assert start == datetime(2026, 12, 9, 9, 15) and end == NOW
    assert "1 candles for 1 of 1 stocks" in msg


def test_move_only_moves_past_days_that_pass_checks():
    q = mock.MagicMock()
    with mock.patch.object(it.md, "load_stocks", return_value=[STOCK]), mock.patch.object(it, "ensure_tables"), \
         mock.patch.object(it.md, "query", return_value=[{"TRADE_DATE": date(2026, 12, 7)},
                                                         {"TRADE_DATE": date(2026, 12, 8)}]) as dq, \
         mock.patch.object(it, "check_day", side_effect=[(["3 candles outside 09:15 to 15:29"], 3, 1),
                                                         ([], 375, 1)]), \
         mock.patch.object(it, "move_day") as mv:
        msg, ok = it.run_move(client=q, now=datetime(2026, 12, 9, 9, 0))
    assert "TRADE_DATE < @d" in dq.call_args[0][1] and dq.call_args[1]["d"] == date(2026, 12, 9)
    assert not ok and "2026-12-07: NOT moved" in msg
    mv.assert_called_once_with(q, date(2026, 12, 8))


def test_move_with_nothing_waiting():
    with mock.patch.object(it.md, "load_stocks", return_value=[STOCK]), mock.patch.object(it, "ensure_tables"), \
         mock.patch.object(it.md, "query", return_value=[]), mock.patch.object(it, "move_day") as mv:
        msg, ok = it.run_move(client=mock.MagicMock(), now=datetime(2026, 12, 9, 9, 0))
    assert ok and "No past day" in msg and not mv.called


def test_pull_after_close_keeps_the_full_day():
    got = it.minute_rows(STOCK, [candle("09:15"), candle("15:29")], NOW, datetime(2026, 12, 9, 15, 45))
    assert [r["CANDLE_TIME"].strftime("%H:%M") for r in got] == ["09:15", "15:29"]


def test_check_day_reports_problems():
    with mock.patch.object(it.md, "query", return_value=[
            {"N": 10, "STOCKS": 1, "BAD_TIME": 2, "BAD_PRICE": 1, "BAD_VOLUME": 0}]):
        problems, n, have = it.check_day(mock.MagicMock(), date(2026, 12, 9), 10)
    assert len(problems) == 3 and "only 1 of 10 stocks" in problems[-1]


def test_backfill_refuses_market_hours_and_resumes():
    assert "market hours" in it.run_backfill(30, now=datetime(2026, 12, 9, 11, 0))
    kite = mock.MagicMock()
    kite.minute_candles.return_value = [candle("09:15")]
    with mock.patch.object(it.md, "load_stocks", return_value=[STOCK, {**STOCK, "ISIN_NUMBER": "X", "SYMBOL": "X"}]), \
         mock.patch.object(it, "ensure_tables"), \
         mock.patch.object(it, "stored_ranges", return_value={"X": (date(2026, 11, 10), date(2026, 12, 5))}), \
         mock.patch.object(it, "append_master", return_value=2) as ap:
        msg = it.run_backfill(30, kite=kite, client=mock.MagicMock(), now=datetime(2026, 12, 9, 18, 0))
    calls = kite.minute_candles.call_args_list
    assert calls[1][0][1] == datetime(2026, 11, 9)                # TCS: full 30 days (call 0 = history check)
    assert calls[2][0][1] == datetime(2026, 12, 6)                # X: resumes after its last stored day
    assert ap.call_args[0][2] == date(2026, 11, 9) and "2 candles added" in msg


def test_backfill_stops_if_kite_has_no_history():
    kite = mock.MagicMock()
    kite.minute_candles.return_value = []
    with mock.patch.object(it.md, "load_stocks", return_value=[STOCK]), mock.patch.object(it, "ensure_tables"), \
         mock.patch.object(it, "append_master") as ap:
        msg = it.run_backfill(365, kite=kite, client=mock.MagicMock(), now=datetime(2026, 12, 13, 12, 0))
    assert "Backfill stopped" in msg and not ap.called


def test_bucket_view_counts_from_915():
    sql = it.bucket_view_sql(it.VIEW_5MIN, 5)
    assert "TIME '09:15:00'" in sql and "* 5 MINUTE" in sql and it.VIEW_ALL in sql
