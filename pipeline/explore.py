"""See what each Kite API returns, before we store anything.

  ./kite explore instruments
  ./kite explore historical --symbol TCS
  ./kite explore quote --symbol TCS
  ./kite explore holdings | positions | orders | trades | margins | profile | gtt

Prints every field name, its type, and a few sample rows. Nothing is saved.
"""
from datetime import date, timedelta

import pandas as pd

APIS = ["instruments", "historical", "quote", "ohlc", "ltp", "holdings", "positions",
        "orders", "trades", "margins", "profile", "gtt"]


def _flatten(rows) -> pd.DataFrame:
    if isinstance(rows, dict):
        rows = [rows]
    return pd.json_normalize(rows) if rows else pd.DataFrame()


def _token(kite, symbol: str) -> int:
    df = pd.DataFrame(kite.instruments("NSE"))
    hit = df[df["tradingsymbol"] == symbol.upper()]
    if hit.empty:
        raise SystemExit(f"{symbol} not found on NSE.")
    return int(hit.iloc[0]["instrument_token"])


def fetch(kite, api: str, symbol: str) -> pd.DataFrame:
    if api == "instruments":
        df = pd.DataFrame(kite.instruments("NSE"))
        print(f"Total NSE rows: {len(df)}. By segment and type:")
        print(df.groupby(["segment", "instrument_type"]).size().to_string(), "\n")
        return df[(df["segment"] == "NSE") & (df["instrument_type"] == "EQ")]
    if api == "historical":
        rows = kite.historical_data(_token(kite, symbol), date.today() - timedelta(days=10), date.today(), "day")
        return _flatten(rows)
    if api in ("quote", "ohlc", "ltp"):
        data = getattr(kite, api)([f"NSE:{symbol.upper()}"])
        return _flatten(list(data.values()))
    if api == "positions":
        return _flatten(kite.positions().get("net", []))
    if api == "margins":
        return _flatten(kite.margins("equity"))
    if api == "gtt":
        return _flatten(kite.get_gtts())
    return _flatten(getattr(kite, api)())


def explore(kite, api: str, symbol: str = "TCS") -> None:
    df = fetch(kite, api, symbol)
    print(f"API: {api}   rows returned: {len(df)}   fields: {len(df.columns)}\n")
    if df.empty:
        print("No rows right now (normal for orders/trades/positions on a day you did not trade).")
        return
    print("FIELD                               TYPE       EXAMPLE")
    first = df.iloc[0]
    for col in df.columns:
        print(f"{col:<35} {str(df[col].dtype):<10} {str(first[col])[:40]}")
    print("\nFirst rows:")
    with pd.option_context("display.max_columns", 12, "display.width", 200):
        print(df.head(3).to_string())
