import importlib.util
import pathlib
from datetime import date, datetime
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "nse_delivery_main", pathlib.Path(__file__).resolve().parents[1] / "nse_delivery" / "main.py")
nd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nd)

FILE = (
    "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, "
    "AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
    "TCS, EQ, 08-Dec-2026, 4000, 4001, 4050, 3990, 4020, 4021, 4015.5, 1200000, 48186.00, 85000, 720000, 60.00\n"
    "OLDNAME, BE, 08-Dec-2026, 10, 10, 11, 9, 10, 10, 10.1, 5000, 0.51, 40, 5000, 100.00\n"
    "SOMEBOND, N1, 08-Dec-2026, 100, 100, 100, 100, 100, 100, 100, 10, 0.01, 1, -, -\n"
)
STOCKS = [
    {"ISIN_NUMBER": "INE467B01029", "SYMBOL": "TCS", "SERIES": "EQ", "PREVIOUS_SYMBOL": None},
    {"ISIN_NUMBER": "INE000X01010", "SYMBOL": "NEWNAME", "SERIES": "BE", "PREVIOUS_SYMBOL": "OLDNAME"},
]
TS = datetime(2026, 12, 8, 20, 0)


def test_parse_reads_the_five_fields_and_matches_isin():
    rows = nd.parse(FILE, date(2026, 12, 8), nd.make_isin_lookup(STOCKS), TS)
    tcs, old, bond = rows
    assert (tcs["ISIN_NUMBER"], tcs["TTL_TRD_QNTY"], tcs["TURNOVER_LACS"]) == ("INE467B01029", 1200000, 48186.0)
    assert (tcs["NO_OF_TRADES"], tcs["DELIV_QTY"], tcs["DELIV_PER"]) == (85000, 720000, 60.0)
    assert old["ISIN_NUMBER"] == "INE000X01010"            # matched through the previous symbol
    assert bond["ISIN_NUMBER"] is None and bond["DELIV_QTY"] is None   # kept, with blanks
    assert list(tcs) == [c for c, _, _ in nd.COLUMNS]


def test_unrecognised_layout_stops():
    import pytest
    with pytest.raises(ValueError):
        nd.parse("A,B\n1,2\n", date(2026, 12, 8), lambda s, r: None, TS)


def test_run_skips_stored_days_and_weekends_and_handles_missing_files():
    fetched = []

    def fetch(day):
        fetched.append(day)
        return FILE if day == date(2026, 12, 8) else None

    with mock.patch.object(nd, "ensure_tables"), \
         mock.patch.object(nd, "stored_days", return_value={date(2026, 12, 7)}), \
         mock.patch.object(nd, "stock_rows", return_value=STOCKS), \
         mock.patch.object(nd, "append_new_only", return_value=3) as ap, \
         mock.patch.object(nd, "refresh_today") as rt:
        msg = nd.run(date(2026, 12, 5), date(2026, 12, 9), client=mock.MagicMock(), pause=0, fetch=fetch)
    assert fetched == [date(2026, 12, 8), date(2026, 12, 9)]   # Sat/Sun skipped, 7th already stored
    assert len(ap.call_args[0][1]) == 3 and rt.called
    assert "1 day(s) loaded, 3 rows added" in msg and "No file for 1 day(s)" in msg


def test_view_joins_adjusted_prices_with_delivery():
    sql = nd.full_view_sql()
    assert "stocks_daily_price_adjusted" in sql and "LEFT JOIN delivery D USING (TRADE_DATE, ISIN_NUMBER)" in sql


def test_file_for_another_day_is_ignored():
    """On a holiday NSE can hand back the previous day's file; it must not be stored."""
    with mock.patch.object(nd, "ensure_tables"), \
         mock.patch.object(nd, "stored_days", return_value=set()), \
         mock.patch.object(nd, "stock_rows", return_value=STOCKS), \
         mock.patch.object(nd, "append_new_only", return_value=3) as ap, \
         mock.patch.object(nd, "refresh_today"):
        msg = nd.run(date(2026, 12, 8), date(2026, 12, 9), client=mock.MagicMock(), pause=0,
                     fetch=lambda day: FILE)   # 9 Dec request gets the 8 Dec file
    assert {r["TRADE_DATE"] for r in ap.call_args[0][1]} == {date(2026, 12, 8)}
    assert "1 day(s) loaded" in msg and "No file for 1 day(s)" in msg


def test_file_date_reads_date1():
    assert nd.file_date(FILE) == date(2026, 12, 8)
    assert nd.file_date("SYMBOL,SERIES\nTCS,EQ\n") is None
