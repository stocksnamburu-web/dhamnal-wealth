from datetime import datetime

import pytest

from stock_master import main

NSE = (
    "﻿SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
    "AAA,Alpha Limited,EQ,06-OCT-2008,5,1,INE000A01011,5\n"
    "BBB,Beta Limited,BE,03-MAY-1995,10,1,INE000B01012,10\n"
    "CCC,Gamma Limited,EQ,01-JAN-2020,1,1,INE000C01013,1\n"
    "NOISIN,No Isin Limited,EQ,01-JAN-2020,1,1,,1\n"
    "AAA2,Alpha Limited,EQ,06-OCT-2008,5,1,INE000A01011,5\n"
)

KITE = (
    "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
    "111,11,AAA2,ALPHA,0,,0,0.05,1,EQ,NSE,NSE\n"
    "222,22,BBB-BE,BETA,0,,0,0.01,1,EQ,NSE,NSE\n"
    "333,33,GOLDETF,GOLD ETF,0,,0,0.01,1,EQ,NSE,NSE\n"
    "256265,1001,NIFTY 50,,0,,0,0,0,EQ,INDICES,NSE\n"
)


def test_nse_one_row_per_isin_and_skips_blank_isin():
    rows = main.parse_nse(NSE.lstrip("﻿"))
    assert [r["ISIN_NUMBER"] for r in rows] == ["INE000A01011", "INE000B01012", "INE000C01013"]
    assert rows[0]["SYMBOL"] == "AAA2"  # last row for an ISIN wins, as in the old code


def test_nse_header_change_stops_the_run():
    with pytest.raises(ValueError):
        main.parse_nse("SYMBOL,NAME\nAAA,Alpha\n")


def test_kite_keeps_nse_cash_only():
    k = main.parse_kite(KITE)
    assert set(k) == {"AAA2", "BBB-BE", "GOLDETF"}


def test_kite_symbol_rule():
    assert main.kite_symbol_for("ABC", "EQ") == "ABC"
    assert main.kite_symbol_for("ABC", "BE") == "ABC-BE"


TS = datetime(2026, 12, 9, 9, 0, 0)


def merged():
    return main.merge(main.parse_nse(NSE), main.parse_kite(KITE), TS)


def test_merge_sources_and_values():
    rows = merged()
    by = {(r["SOURCE"], r["ISIN_NUMBER"] or r["KITE_TRADINGSYMBOL"]): r for r in rows}
    a = by[("BOTH", "INE000A01011")]
    assert a["KITE_INSTRUMENT_TOKEN"] == 111 and a["KITE_EXCHANGE_TOKEN"] == "11"
    assert a["DATE_OF_LISTING"] == "2008-10-06" and a["DOWNLOAD_DATE"] == "2026-12-09"
    assert by[("BOTH", "INE000B01012")]["KITE_TRADINGSYMBOL"] == "BBB-BE"
    assert by[("NSE_ONLY", "INE000C01013")]["KITE_INSTRUMENT_TOKEN"] is None
    assert by[("KITE_ONLY", "GOLDETF")]["ISIN_NUMBER"] is None
    assert main.counts(rows) == {"BOTH": 2, "NSE_ONLY": 1, "KITE_ONLY": 1}
    assert [c for c, _, _ in main.MASTER_COLUMNS] == list(rows[0])


def test_base_first_run_adds_every_isin_but_not_kite_only():
    base = main.update_base([], merged(), TS)
    assert sorted(r["ISIN_NUMBER"] for r in base) == ["INE000A01011", "INE000B01012", "INE000C01013"]
    a = next(r for r in base if r["ISIN_NUMBER"] == "INE000A01011")
    assert a["ON_KITE"] is True and a["KITE_INSTRUMENT_TOKEN"] == 111
    assert a["SYMBOL_CHANGED"] is False and a["KITE_TOKEN_CHANGED"] is False
    assert [c for c, _, _ in main.BASE_COLUMNS] == list(a)


def test_base_tracks_symbol_name_and_token_changes_and_keeps_missing():
    day1 = main.update_base([], merged(), TS)
    nse2 = (
        "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
        "AAANEW,Alpha New Limited,EQ,06-OCT-2008,5,1,INE000A01011,5\n"
        "BBB,Beta Limited,BE,03-MAY-1995,10,1,INE000B01012,10\n"
    )
    kite2 = (
        "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
        "999,99,AAANEW,ALPHA NEW,0,,0,0.05,1,EQ,NSE,NSE\n"
    )
    ts2 = datetime(2026, 12, 10, 9, 0, 0)
    day2 = {r["ISIN_NUMBER"]: r for r in main.update_base(
        day1, main.merge(main.parse_nse(nse2), main.parse_kite(kite2), ts2), ts2)}

    a = day2["INE000A01011"]
    assert (a["SYMBOL_CHANGED"], a["PREVIOUS_SYMBOL"], a["SYMBOL"]) == (True, "AAA2", "AAANEW")
    assert (a["COMPANY_NAME_CHANGED"], a["PREVIOUS_COMPANY_NAME"]) == (True, "Alpha Limited")
    assert (a["KITE_TOKEN_CHANGED"], a["PREVIOUS_KITE_TOKEN"], a["KITE_INSTRUMENT_TOKEN"]) == (True, 111, 999)
    assert a["KITE_TOKEN_CHANGE_DATE"] == "2026-12-10" and a["LAST_SYNC_DATE"] == "2026-12-10"

    b = day2["INE000B01012"]  # on NSE, not on Kite today: last token kept, not a change
    assert b["ON_KITE"] is False and b["KITE_INSTRUMENT_TOKEN"] == 222 and b["KITE_TOKEN_CHANGED"] is False

    c = day2["INE000C01013"]  # missing from NSE today: kept as it was
    assert c["LAST_SYNC_DATE"] == "2026-12-09"

    # Day 3 with no changes: flags stay "yes"
    day3 = {r["ISIN_NUMBER"]: r for r in main.update_base(
        list(day2.values()), main.merge(main.parse_nse(nse2), main.parse_kite(kite2), ts2), ts2)}
    assert day3["INE000A01011"]["SYMBOL_CHANGED"] is True
    assert day3["INE000A01011"]["KITE_TOKEN_CHANGED"] is True


def test_unreadable_values_become_empty():
    assert main.to_date("not a date") is None
    assert main.to_float("") is None and main.to_int("x") is None
