from datetime import date, datetime
from unittest import mock

import pytest

from stock_sector import main as sec

TCS = {"ISIN_NUMBER": "INE467B01029", "SYMBOL": "TCS", "NAME_OF_COMPANY": "TCS Ltd"}
IT = {"MACRO_SECTOR": "Information Technology", "SECTOR": "Information Technology",
      "INDUSTRY": "IT - Services", "BASIC_INDUSTRY": "Computers - Software & Consulting"}
TODAY, TS = date(2027, 1, 1), datetime(2027, 1, 1, 7, 0)


def test_parse_bse_header():
    data = {"Sector": "Industrials", "IndustryNew": "Capital Goods", "IGroup": "Electrical Equipment",
            "ISubGroup": "Heavy Electrical Equipment", "SecurityId": "ABB"}
    assert sec.parse_bse(data) == {"MACRO_SECTOR": "Industrials", "SECTOR": "Capital Goods",
                                   "INDUSTRY": "Electrical Equipment",
                                   "BASIC_INDUSTRY": "Heavy Electrical Equipment"}
    assert sec.parse_bse({"Sector": "", "SecurityId": "X"}) is None


def test_first_classification_covers_all_history():
    rows, close = sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, IT, "BSE")}, {}, TODAY, TS)
    assert close == [] and rows[0]["VALID_FROM"] == date(1900, 1, 1) and rows[0]["IS_CURRENT"]
    assert list(rows[0]) == [c for c, _, _ in sec.COLUMNS]


def test_unchanged_does_nothing_and_change_closes_old_row():
    current = {TCS["ISIN_NUMBER"]: {**IT, "SOURCE": "BSE"}}
    assert sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, IT, "BSE")}, current, TODAY, TS) == ([], [])
    moved = {**IT, "BASIC_INDUSTRY": "IT Enabled Services"}
    rows, close = sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, moved, "BSE")}, current, TODAY, TS)
    assert close == [TCS["ISIN_NUMBER"]] and rows[0]["VALID_FROM"] == TODAY


def test_index_file_never_replaces_a_bse_row():
    current = {TCS["ISIN_NUMBER"]: {**IT, "SOURCE": "BSE"}}
    one_level = {"MACRO_SECTOR": None, "SECTOR": "Information Technology", "INDUSTRY": None, "BASIC_INDUSTRY": None}
    assert sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, one_level, "NSE_INDEX")}, current, TODAY, TS) == ([], [])
    # ...but BSE does replace an index-file row
    current = {TCS["ISIN_NUMBER"]: {**one_level, "SOURCE": "NSE_INDEX"}}
    rows, close = sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, IT, "BSE")}, current, TODAY, TS)
    assert close == [TCS["ISIN_NUMBER"]] and rows[0]["SOURCE"] == "BSE"


OTHER = {"ISIN_NUMBER": "INE000X01010", "SYMBOL": "SMALL", "NAME_OF_COMPANY": "Small Ltd"}
THIRD = {"ISIN_NUMBER": "INE000Y01010", "SYMBOL": "NONE", "NAME_OF_COMPANY": "None Ltd"}


def test_refresh_uses_bse_then_index_files():
    bse = mock.MagicMock(blocked=False)
    bse.scrip_codes.return_value = {TCS["ISIN_NUMBER"]: "532540"}
    bse.classification.return_value = IT
    idx = {OTHER["ISIN_NUMBER"]: {"MACRO_SECTOR": None, "SECTOR": "Chemicals", "INDUSTRY": None,
                                  "BASIC_INDUSTRY": None}}
    with mock.patch.object(sec, "ensure_table"), mock.patch.object(sec, "load_stocks", return_value=[TCS, OTHER, THIRD]), \
         mock.patch.object(sec, "index_sectors", return_value=idx), \
         mock.patch.object(sec, "current_rows", return_value={}), mock.patch.object(sec, "save_changes") as sv, \
         mock.patch.object(sec, "make_views", return_value=(["v"], [])):
        msg = sec.run_refresh(bse=bse, client=mock.MagicMock())
    rows = {r["ISIN_NUMBER"]: r for r in sv.call_args[0][1]}
    assert rows[TCS["ISIN_NUMBER"]]["SOURCE"] == "BSE" and rows[OTHER["ISIN_NUMBER"]]["SOURCE"] == "NSE_INDEX"
    assert "All 4 levels from BSE: 1" in msg and "Unclassified: 1" in msg


def test_refresh_saves_nothing_if_every_source_fails():
    bse = mock.MagicMock(blocked=True)
    bse.scrip_codes.side_effect = RuntimeError("403")
    with mock.patch.object(sec, "ensure_table"), mock.patch.object(sec, "load_stocks", return_value=[TCS] * 6), \
         mock.patch.object(sec, "index_sectors", return_value={}), mock.patch.object(sec, "save_changes") as sv:
        with pytest.raises(RuntimeError, match="Nothing was saved"):
            sec.run_refresh(bse=bse, client=mock.MagicMock())
    assert not sv.called


def test_bse_stops_after_repeated_refusals():
    http = mock.MagicMock()
    http.get.return_value = mock.MagicMock(status_code=403)
    b = sec.Bse(session=http, pause=0)
    with mock.patch.object(sec.time, "sleep"):
        with pytest.raises(RuntimeError, match="kept failing"):
            b.classification("500002")          # 3 refusals: this stock fails
        assert not b.blocked
        with pytest.raises(RuntimeError, match="skipped for this run"):
            b.classification("500003")          # 5 in a row: BSE skipped for the run
    assert b.blocked


def test_index_file_parsing():
    http = mock.MagicMock()
    ok = mock.MagicMock(status_code=200)
    ok.text = "Company Name,Industry,Symbol,Series,ISIN Code\nTata Consultancy,Information Technology,TCS,EQ,INE467B01029\n"
    ok.content = ok.text.encode()
    http.get.return_value = ok
    got = sec.index_sectors(http)
    assert got == {"INE467B01029": {"MACRO_SECTOR": None, "SECTOR": "Information Technology",
                                    "INDUSTRY": None, "BASIC_INDUSTRY": None}}


def test_view_sql_matches_on_date():
    sql = sec.view_sql("stocks_daily_price_with_sector", "stocks_daily_price_master", "TRADE_DATE")
    assert "T.TRADE_DATE >= S.VALID_FROM" in sql and "COALESCE(S.SECTOR, 'UNCLASSIFIED')" in sql


def test_read_file(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("ISIN,Macro_Sector,Sector,Industry,Basic_Industry\nINE467B01029,IT,IT,Svc,Soft\n,,,,\n")
    assert sec.read_file(p) == {"INE467B01029": {"MACRO_SECTOR": "IT", "SECTOR": "IT",
                                                 "INDUSTRY": "Svc", "BASIC_INDUSTRY": "Soft"}}


def test_mac_script_parse_and_resume(tmp_path):
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location(
        "nse_csv", pathlib.Path(__file__).resolve().parents[1] / "stock_sector" / "nse_sector_to_csv.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.parse({"industryInfo": {"macro": "Energy", "basicIndustry": "Oil Exploration"}}) == {
        "MACRO_SECTOR": "Energy", "SECTOR": "", "INDUSTRY": "", "BASIC_INDUSTRY": "Oil Exploration"}
    assert m.parse({}) is None
    f = tmp_path / "s.csv"
    f.write_text("ISIN_NUMBER,SYMBOL,MACRO_SECTOR,SECTOR,INDUSTRY,BASIC_INDUSTRY\nINE1,A,x,x,x,x\n")
    assert m.already_done(str(f)) == {"INE1"}
    # its output loads with the cloud job's file reader (empty levels become empty)
    assert sec.read_file(f)["INE1"]["SECTOR"] == "x"
