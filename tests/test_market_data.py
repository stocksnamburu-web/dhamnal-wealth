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
         mock.patch.object(md, "upsert_recent", return_value=(1, 0)) as ap, \
         mock.patch.object(md, "append_new_only", return_value=0), \
         mock.patch.object(md, "refresh_daily_today") as rt, \
         mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "stored_closes", return_value={}):
        msg = md.run_daily(date(2026, 12, 8), ["TCS"], kite=kite, client=client)
    ls.assert_called_once_with(client, ["TCS"])
    assert kite.daily_candles.call_args[0] == (2953217, date(2026, 11, 28), date(2026, 12, 8))
    assert ap.call_args[0][4] == ["TRADE_DATE", "ISIN_NUMBER"] and rt.called
    assert "1 new rows" in msg and "0 rows corrected" in msg


def test_snapshot_rejects_unknown_slot():
    import pytest
    with pytest.raises(ValueError):
        md.run_snapshot("10:00", kite=mock.MagicMock(), client=mock.MagicMock())


def test_login_helpers():
    assert login.request_token_from("https://x.example/cb?action=login&request_token=abc123&status=success") == "abc123"
    assert login.request_token_from("abc123") == "abc123"
    assert len(login.checksum("k", "r", "s")) == 64


def test_holidays_and_weekends():
    hol = md.load_holidays()
    assert date(2026, 12, 25) in hol
    assert md.is_trading_day(date(2026, 12, 24), hol)
    assert not md.is_trading_day(date(2026, 12, 25), hol)      # Christmas
    assert not md.is_trading_day(date(2026, 12, 26), hol)      # Saturday


def test_find_adjustment_spots_a_split():
    rows = [{"TRADE_DATE": date(2026, 12, d), "CLOSE": c} for d, c in ((7, 500.0), (8, 505.0), (9, 510.0))]
    d7, d8, d9 = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)
    assert md.find_adjustment(rows, {d7: 500.2}) is None                      # tiny difference
    assert md.find_adjustment(rows, {d7: 1000.0, d8: 1010.0}) == (d7, 1000.0, 500.0)  # 2-for-1
    assert md.find_adjustment(rows, {d7: 1000.0, d8: 1010.0, d9: 510.0}) == (d7, 1000.0, 500.0)  # ex-date 9th
    assert md.find_adjustment(rows, {}) is None                               # nothing stored yet


def test_find_adjustment_ignores_corrected_provisional_closes():
    rows = [{"TRADE_DATE": date(2026, 12, d), "CLOSE": c} for d, c in ((10, 801.1), (11, 797.2), (14, 774.65))]
    d10, d11, d14 = date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 14)
    # KABRAEXTRU on 15 Dec: only the latest stored day differed (provisional close)
    assert md.find_adjustment(rows, {d10: 801.1, d11: 797.2, d14: 771.2}) is None
    # one old day off, then a matching day: not a split
    assert md.find_adjustment(rows, {d10: 813.8, d11: 797.2, d14: 774.65}) is None
    # two days off by different amounts: corrections, not a split
    assert md.find_adjustment(rows, {d10: 813.8, d11: 780.0, d14: 774.65}) is None


def test_daily_reloads_adjusted_history_after_a_split():
    kite = mock.MagicMock()
    kite.daily_candles.return_value = [["2026-12-07T00:00:00+0530", 1, 2, 0.5, 500, 10],
                                       ["2026-12-08T00:00:00+0530", 1, 2, 0.5, 505, 10]]
    stored = {STOCK["ISIN_NUMBER"]: {date(2026, 12, 7): 1000.0, date(2026, 12, 8): 1010.0}}
    with mock.patch.object(md, "load_stocks", return_value=[STOCK]), \
         mock.patch.object(md, "append_new_only", return_value=0) as ap, \
         mock.patch.object(md, "upsert_recent", return_value=(0, 0)) as up, \
         mock.patch.object(md, "refresh_daily_today"), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "stored_closes", return_value=stored), \
         mock.patch.object(md, "replace_stock_adjusted") as rep, mock.patch.object(md, "load") as ld:
        msg = md.run_daily(date(2026, 12, 8), ["TCS"], kite=kite, client=mock.MagicMock())
    assert "Splits/bonuses found: 1 (1 reloaded" in msg
    # the split stock's rows never correct the master (it keeps raw prices)
    assert all(not c[0][1] for c in up.call_args_list)
    assert len(ap.call_args_list[0][0][1]) == 2 and ap.call_args_list[0][0][2] == md.DAILY_MASTER
    assert kite.daily_candles.call_args[0] == (2953217, date(2020, 1, 1), date(2026, 12, 8))
    assert rep.call_args[0][1] == STOCK["ISIN_NUMBER"]
    event = ld.call_args[0][1][0]
    assert event["DETECTED_RATIO"] == 2.0 and ld.call_args[0][2] == md.CA_LOG


def test_snapshot_skips_holidays_and_closed_market():
    with mock.patch.object(md, "now_ist", return_value=datetime(2026, 12, 25, 9, 30)):
        assert "not an NSE trading day" in md.run_snapshot("09:30", kite=mock.MagicMock(), client=mock.MagicMock())
    kite = mock.MagicMock()
    kite.quotes.return_value = {"NSE:TCS": {"last_trade_time": "2026-12-23 15:29:59", "last_price": 1}}
    with mock.patch.object(md, "now_ist", return_value=datetime(2026, 12, 24, 9, 30)), \
         mock.patch.object(md, "load_stocks", return_value=[STOCK]), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "query") as q, mock.patch.object(md, "append_new_only") as ap:
        msg = md.run_snapshot("09:30", kite=kite, client=mock.MagicMock())
    assert "market looks closed" in msg and not q.called and not ap.called


def test_backfill_bookmark_after_a_one_day_test_fetches_full_history():
    s = {**STOCK, "DATE_OF_LISTING": date(2004, 8, 25)}
    only_today = {STOCK["ISIN_NUMBER"]: (date(2026, 12, 9), date(2026, 12, 9))}
    assert md.backfill_bookmark(s, only_today) is None                      # full history needed
    done = {STOCK["ISIN_NUMBER"]: (date(2020, 1, 1), date(2026, 12, 9))}
    assert md.backfill_bookmark(s, done) == date(2026, 12, 9)              # resume from last day
    new_listing = {**STOCK, "DATE_OF_LISTING": date(2024, 5, 10)}
    assert md.backfill_bookmark(new_listing, {STOCK["ISIN_NUMBER"]: (date(2024, 5, 10), date(2026, 12, 1))}) \
        == date(2026, 12, 1)
    assert md.backfill_bookmark(s, {}) is None


def test_today_table_rebuilt_before_reloads_and_reloads_have_a_time_budget():
    kite = mock.MagicMock()
    kite.daily_candles.return_value = [["2026-12-07T00:00:00+0530", 1, 2, 0.5, 500, 10],
                                       ["2026-12-08T00:00:00+0530", 1, 2, 0.5, 505, 10]]
    stored = {STOCK["ISIN_NUMBER"]: {date(2026, 12, 7): 1000.0, date(2026, 12, 8): 1010.0}}
    order = []
    with mock.patch.object(md, "load_stocks", return_value=[STOCK]), \
         mock.patch.object(md, "append_new_only", return_value=0), \
         mock.patch.object(md, "upsert_recent", return_value=(0, 0)), \
         mock.patch.object(md, "refresh_daily_today", side_effect=lambda c: order.append("today")), \
         mock.patch.object(md, "ensure_tables"), mock.patch.object(md, "stored_closes", return_value=stored), \
         mock.patch.object(md, "reload_adjusted", side_effect=lambda *a: order.append("reload")):
        md.run_daily(date(2026, 12, 8), ["TCS"], kite=kite, client=mock.MagicMock())
        assert order == ["today", "reload"]
        with mock.patch.object(md, "RELOAD_BUDGET_MINUTES", -1):
            msg = md.run_daily(date(2026, 12, 8), ["TCS"], kite=kite, client=mock.MagicMock())
    assert "0 reloaded, 1 left for the next run" in msg


def test_snapshot_slot_follows_the_clock():
    at = lambda h, m: datetime(2026, 12, 18, h, m)
    assert md.snapshot_slot(at(9, 0)) is None                       # before the open
    assert md.snapshot_slot(at(9, 30), "09:30") == "09:30"          # on time
    assert md.snapshot_slot(at(9, 38), "09:30") == "09:30"          # a little late
    assert md.snapshot_slot(at(11, 42), "09:30") == "11:42"         # late: its real time
    assert md.snapshot_slot(at(12, 1)) == "12:00"                   # manual, near a slot
    assert md.snapshot_slot(at(11, 42)) == "11:42"                  # manual
    assert md.snapshot_slot(at(23, 36), "09:30") == "CLOSE"         # after the close
    assert md.snapshot_slot(at(15, 30)) == "CLOSE"


def test_late_snapshot_saves_as_close_and_replaces_it():
    kite = mock.MagicMock()
    kite.quotes.return_value = {"NSE:TCS": {"last_trade_time": "2026-12-18 15:59:59", "last_price": 1}}
    with mock.patch.object(md, "load_stocks", return_value=[STOCK]), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "query") as q, mock.patch.object(md, "load"), \
         mock.patch.object(md, "append_new_only", return_value=1) as ap:
        msg = md.run_snapshot("09:30", kite=kite, client=mock.MagicMock(), now=datetime(2026, 12, 18, 23, 36))
    assert "Snapshot CLOSE" in msg
    assert ap.call_args[0][1][0]["SNAPSHOT_SLOT"] == "CLOSE"
    assert any("DELETE FROM `" + md.SNAP_MASTER in c[0][1] for c in q.call_args_list)


def test_trading_days_and_last_trading_day():
    hol = md.load_holidays()
    assert md.trading_days(date(2026, 12, 18), date(2026, 12, 27), hol) == [
        date(2026, 12, 18), date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)]
    assert md.last_trading_day(date(2026, 12, 27), hol) == date(2026, 12, 24)   # Sunday -> Thu (25th holiday)


def test_daily_catchup_finds_missed_days_and_reaches_back():
    stocks = [STOCK] * 100
    counts = [{"TRADE_DATE": d, "N": 100} for d in md.trading_days(date(2026, 11, 24), date(2026, 12, 18))]
    kite = mock.MagicMock()
    with mock.patch.object(md, "load_stocks", return_value=stocks), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "query", return_value=counts), \
         mock.patch.object(md, "run_daily", return_value="done") as rd:
        msg = md.run_daily_catchup(kite=kite, client=mock.MagicMock(), now=datetime(2026, 12, 27, 19, 0))
    assert "21 Dec, 22 Dec, 23 Dec, 24 Dec" in msg
    end, = rd.call_args[0][:1]
    assert end == date(2026, 12, 24) and rd.call_args[1]["days"] == 10


def test_daily_catchup_needs_no_kite_when_complete_and_waits_for_login():
    stocks = [STOCK] * 100
    full = [{"TRADE_DATE": d, "N": 99} for d in md.trading_days(date(2026, 11, 24), date(2026, 12, 24))]
    with mock.patch.object(md, "load_stocks", return_value=stocks), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "query", return_value=full), \
         mock.patch.object(md.Kite, "from_secrets") as fs:
        assert "nothing missing" in md.run_daily_catchup(client=mock.MagicMock(), now=datetime(2026, 12, 27, 19, 0))
    assert not fs.called
    kite = mock.MagicMock()
    kite.check.side_effect = md.LoginNeeded("no")
    with mock.patch.object(md, "load_stocks", return_value=stocks), mock.patch.object(md, "ensure_tables"), \
         mock.patch.object(md, "query", return_value=full[:-3]), mock.patch.object(md, "run_daily") as rd:
        msg = md.run_daily_catchup(kite=kite, client=mock.MagicMock(), now=datetime(2026, 12, 27, 19, 0))
    assert "waiting for today's Kite login" in msg and not rd.called
