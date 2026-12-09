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


def test_merge_sources_and_values():
    ts = datetime(2026, 12, 9, 9, 0, 0)
    rows = main.merge(main.parse_nse(NSE), main.parse_kite(KITE), "2026-12-09", 2, ts)
    by = {(r["SOURCE"], r["ISIN_NUMBER"] or r["KITE_TRADINGSYMBOL"]): r for r in rows}
    a = by[("BOTH", "INE000A01011")]
    assert a["KITE_INSTRUMENT_TOKEN"] == 111 and a["KITE_EXCHANGE_TOKEN"] == "11"
    assert a["DATE_OF_LISTING"] == "2008-10-06" and a["RUN_NUMBER"] == 2
    assert by[("BOTH", "INE000B01012")]["KITE_TRADINGSYMBOL"] == "BBB-BE"
    assert by[("NSE_ONLY", "INE000C01013")]["KITE_INSTRUMENT_TOKEN"] is None
    assert by[("KITE_ONLY", "GOLDETF")]["ISIN_NUMBER"] is None
    assert main.counts(rows) == {"BOTH": 2, "NSE_ONLY": 1, "KITE_ONLY": 1}
    assert {c for c, _, _ in main.COLUMNS} == set(rows[0])


def test_unreadable_values_become_empty():
    assert main.to_date("not a date") is None
    assert main.to_float("") is None and main.to_int("x") is None
