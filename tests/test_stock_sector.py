from datetime import date, datetime
from unittest import mock

import pytest

from stock_sector import main as sec

TCS = {"ISIN_NUMBER": "INE467B01029", "SYMBOL": "TCS", "NAME_OF_COMPANY": "TCS Ltd"}
IT = {"MACRO_SECTOR": "Information Technology", "SECTOR": "Information Technology",
      "INDUSTRY": "IT - Services", "BASIC_INDUSTRY": "Computers - Software & Consulting"}
TODAY, TS = date(2027, 1, 1), datetime(2027, 1, 1, 7, 0)


def test_parse_classification():
    data = {"industryInfo": {"macro": "Information Technology", "sector": "Information Technology",
                             "industry": "IT - Services", "basicIndustry": "Computers - Software & Consulting"}}
    assert sec.parse_classification(data) == IT
    assert sec.parse_classification({"industryInfo": {}}) is None
    assert sec.parse_classification({}) is None


def test_first_classification_covers_all_history():
    rows, close = sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, IT)}, {}, TODAY, "NSE_QUOTE", TS)
    assert close == [] and rows[0]["VALID_FROM"] == date(1900, 1, 1) and rows[0]["IS_CURRENT"]
    assert list(rows[0]) == [c for c, _, _ in sec.COLUMNS]


def test_unchanged_does_nothing_and_change_closes_old_row():
    current = {TCS["ISIN_NUMBER"]: {**IT}}
    assert sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, IT)}, current, TODAY, "NSE_QUOTE", TS) == ([], [])
    moved = {**IT, "BASIC_INDUSTRY": "IT Enabled Services"}
    rows, close = sec.plan_changes({TCS["ISIN_NUMBER"]: (TCS, moved)}, current, TODAY, "NSE_QUOTE", TS)
    assert close == [TCS["ISIN_NUMBER"]] and rows[0]["VALID_FROM"] == TODAY


def test_refresh_saves_nothing_if_nse_blocks():
    nse = mock.MagicMock()
    nse.classification.side_effect = RuntimeError("403")
    with mock.patch.object(sec, "ensure_table"), mock.patch.object(sec, "load_stocks", return_value=[TCS] * 4), \
         mock.patch.object(sec, "save_changes") as sv:
        with pytest.raises(RuntimeError, match="Nothing was saved"):
            sec.run_refresh(nse=nse, client=mock.MagicMock())
    assert not sv.called


def test_refresh_keeps_unclassified_stocks_as_they_were():
    nse = mock.MagicMock()
    nse.classification.side_effect = [IT, None]
    other = {"ISIN_NUMBER": "X", "SYMBOL": "SMEX", "NAME_OF_COMPANY": "Small"}
    with mock.patch.object(sec, "ensure_table"), mock.patch.object(sec, "load_stocks", return_value=[TCS, other]), \
         mock.patch.object(sec, "current_rows", return_value={}), mock.patch.object(sec, "save_changes") as sv, \
         mock.patch.object(sec, "make_views", return_value=(["v"], [])):
        msg = sec.run_refresh(nse=nse, client=mock.MagicMock())
    rows = sv.call_args[0][1]
    assert [r["ISIN_NUMBER"] for r in rows] == [TCS["ISIN_NUMBER"]]
    assert "1 of 2 stocks classified" in msg and "Not classified by NSE: 1" in msg


def test_nse_refreshes_cookies_on_403():
    http = mock.MagicMock()
    blocked, ok = mock.MagicMock(status_code=403), mock.MagicMock(status_code=200)
    ok.json.return_value = {"industryInfo": {"macro": "Energy"}}
    http.get.side_effect = [mock.MagicMock(status_code=200), blocked, mock.MagicMock(status_code=200), ok]
    assert sec.Nse(session=http, pause=0).classification("ONGC")["MACRO_SECTOR"] == "Energy"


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
