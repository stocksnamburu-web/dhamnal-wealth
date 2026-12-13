"""
Sector for every stock: NSE's 4-level classification, with history.

Runs as a Cloud Run JOB on the 1st of each month (07:00 IST). It only READS the
stock list (dw_nse_kite_first_download.stocks_nse_kite_base_master).

Dataset dw_kite_market_data, all dates IST.

TABLE stock_sector  (one row per ISIN per period; nothing is ever deleted)
  ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY,
  MACRO_SECTOR, SECTOR, INDUSTRY, BASIC_INDUSTRY   NSE's 4 levels
  VALID_FROM, VALID_TO                             VALID_TO empty = current
  IS_CURRENT, SOURCE (NSE_QUOTE or MANUAL_FILE), LOAD_TIMESTAMP

  - A stock's FIRST classification is valid from 1900-01-01, so all its stored
    history gets a sector too.
  - If NSE changes a stock's classification, the old row is closed (VALID_TO =
    the day before) and a new row starts today.
  - A stock NSE does not classify, or that fails, keeps its last known row.
  - If fewer than half the stocks come back classified (e.g. NSE blocked the
    request), nothing is saved and the job fails, so a bad run can't wipe anything.

VIEWS (sector added by default; matched on ISIN and the row's date, so old
prices show the sector that applied then). Stocks without a sector show
UNCLASSIFIED rather than dropping out.
  stocks_daily_price_with_sector, stocks_daily_price_adjusted_with_sector,
  stocks_daily_delivery_with_sector, stocks_daily_full_with_sector,
  stocks_intraday_snapshot_with_sector, stocks_intraday_1min_with_sector,
  stocks_intraday_2min_with_sector, stocks_intraday_5min_with_sector
  A view is (re)made only when its source table exists; each run checks again.

SOURCE: NSE's stock quote data (www.nseindia.com/api/quote-equity), one call per
stock, about 1 a second (about 45 minutes for all stocks).
FALLBACK (NSE blocks Google Cloud, so this is the normal route): on your own
computer run  python3 nse_sector_to_csv.py  (standard library only; writes
sectors.csv), upload it to Cloud Shell, then
  python3 stock_sector/main.py load-file ~/sectors.csv
Columns: ISIN_NUMBER, MACRO_SECTOR, SECTOR, INDUSTRY, BASIC_INDUSTRY (SYMBOL optional).

Test mode: python stock_sector/main.py refresh --symbols TCS,RELIANCE,INFY
"""

import argparse
import csv
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
LOCATION = os.environ.get("BQ_LOCATION", "asia-south1")
DATASET_ID = os.environ.get("DATASET_ID", "dw_kite_market_data")
STOCK_TABLE = os.environ.get(
    "STOCK_TABLE", f"{PROJECT_ID}.dw_nse_kite_first_download.stocks_nse_kite_base_master")
SECTOR_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stock_sector"

NSE_HOME = "https://www.nseindia.com/"
NSE_QUOTE = "https://www.nseindia.com/api/quote-equity"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}
PAUSE_SECONDS = 1.0           # be gentle with NSE
FIRST_VALID_FROM = date(1900, 1, 1)
MIN_CLASSIFIED = 0.5          # below this share of stocks, assume NSE blocked us
LEVELS = ("MACRO_SECTOR", "SECTOR", "INDUSTRY", "BASIC_INDUSTRY")
NSE_KEYS = {"MACRO_SECTOR": "macro", "SECTOR": "sector",
            "INDUSTRY": "industry", "BASIC_INDUSTRY": "basicIndustry"}
UNCLASSIFIED = "UNCLASSIFIED"

COLUMNS = [
    ("ISIN_NUMBER", "STRING", "The stock"),
    ("SYMBOL", "STRING", "NSE symbol when loaded"),
    ("NAME_OF_COMPANY", "STRING", "Company name when loaded"),
    ("MACRO_SECTOR", "STRING", "NSE level 1, e.g. Information Technology"),
    ("SECTOR", "STRING", "NSE level 2"),
    ("INDUSTRY", "STRING", "NSE level 3"),
    ("BASIC_INDUSTRY", "STRING", "NSE level 4, the most detailed"),
    ("VALID_FROM", "DATE", "First day this classification applies"),
    ("VALID_TO", "DATE", "Last day it applies; empty = current"),
    ("IS_CURRENT", "BOOL", "Yes for the stock's latest classification"),
    ("SOURCE", "STRING", "NSE_QUOTE or MANUAL_FILE"),
    ("LOAD_TIMESTAMP", "DATETIME", "When this row was loaded, IST"),
]
COLS = ", ".join(n for n, _, _ in COLUMNS)

# (view, source table, date column) -- dataset dw_kite_market_data
VIEWS = [
    ("stocks_daily_price_with_sector", "stocks_daily_price_master", "TRADE_DATE"),
    ("stocks_daily_price_adjusted_with_sector", "stocks_daily_price_adjusted", "TRADE_DATE"),
    ("stocks_daily_delivery_with_sector", "stocks_daily_delivery_master", "TRADE_DATE"),
    ("stocks_daily_full_with_sector", "stocks_daily_full", "TRADE_DATE"),
    ("stocks_intraday_snapshot_with_sector", "stocks_intraday_snapshot_master", "TRADE_DATE"),
    ("stocks_intraday_1min_with_sector", "stocks_intraday_1min_all", "TRADE_DATE"),
    ("stocks_intraday_2min_with_sector", "stocks_intraday_2min", "TRADE_DATE"),
    ("stocks_intraday_5min_with_sector", "stocks_intraday_5min", "TRADE_DATE"),
]


def now_ist():
    return datetime.now(IST).replace(tzinfo=None, microsecond=0)


def clean(v):
    v = (v or "").strip() if isinstance(v, str) else None
    return v or None


# ---------------------------------------------------------------------------
# NSE
# ---------------------------------------------------------------------------

class Nse:
    def __init__(self, session=None, pause=PAUSE_SECONDS):
        self.http = session or requests.Session()
        self.http.headers.update(HEADERS)
        self.pause = pause
        self.warmed = False

    def warm_up(self):
        """NSE's API needs the cookies its home page sets."""
        self.http.get(NSE_HOME, timeout=30)
        self.warmed = True

    def classification(self, symbol):
        """{MACRO_SECTOR: .., SECTOR: .., INDUSTRY: .., BASIC_INDUSTRY: ..} or None."""
        if not self.warmed:
            self.warm_up()
        for attempt in range(3):
            time.sleep(self.pause)
            r = self.http.get(NSE_QUOTE, params={"symbol": symbol}, timeout=30,
                              headers={"Referer": f"{NSE_HOME}get-quotes/equity?symbol={symbol}"})
            if r.status_code in (401, 403):
                self.warm_up()            # cookies expired: get fresh ones and retry
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** (attempt + 1))
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return parse_classification(r.json())
        raise RuntimeError(f"NSE kept refusing {symbol} (last status {r.status_code})")


def parse_classification(data):
    info = (data or {}).get("industryInfo") or {}
    out = {k: clean(info.get(nse)) for k, nse in NSE_KEYS.items()}
    return out if any(out.values()) else None


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------

def bq():
    from google.cloud import bigquery
    return bigquery.Client(project=PROJECT_ID, location=LOCATION)


def query(client, sql, **params):
    from google.cloud import bigquery
    kinds = {str: "STRING", date: "DATE"}
    qp = [bigquery.ArrayQueryParameter(k, "STRING", v) if isinstance(v, list)
          else bigquery.ScalarQueryParameter(k, kinds[type(v)], v) for k, v in params.items()]
    return list(client.query(sql, job_config=bigquery.QueryJobConfig(query_parameters=qp)).result())


def ensure_table(client):
    from google.cloud import bigquery
    ds = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    ds.location = LOCATION
    client.create_dataset(ds, exists_ok=True)
    t = bigquery.Table(SECTOR_TABLE, schema=[bigquery.SchemaField(n, k, description=d)
                                             for n, k, d in COLUMNS])
    t.description = "NSE 4-level sector classification per ISIN, with history (VALID_FROM / VALID_TO)."
    t.clustering_fields = ["ISIN_NUMBER"]
    client.create_table(t, exists_ok=True)


def load_stocks(client, symbols=None):
    sql = (f"SELECT ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY FROM `{STOCK_TABLE}` "
           f"WHERE ISIN_NUMBER IS NOT NULL")
    rows = [dict(r.items()) for r in query(client, sql)]
    return [r for r in rows if r["SYMBOL"] in symbols] if symbols else rows


def current_rows(client):
    return {r["ISIN_NUMBER"]: dict(r.items()) for r in query(
        client, f"SELECT {COLS} FROM `{SECTOR_TABLE}` WHERE IS_CURRENT")}


def view_sql(view, source, date_col):
    v = f"{PROJECT_ID}.{DATASET_ID}.{view}"
    src = f"{PROJECT_ID}.{DATASET_ID}.{source}"
    levels = ",\n  ".join(f"COALESCE(S.{lv}, '{UNCLASSIFIED}') AS {lv}" for lv in LEVELS)
    return f"""
CREATE OR REPLACE VIEW `{v}`
OPTIONS (description = "{source} with NSE sector columns added (sector that applied on that date).")
AS
SELECT T.*,
  {levels}
FROM `{src}` T
LEFT JOIN `{SECTOR_TABLE}` S
  ON S.ISIN_NUMBER = T.ISIN_NUMBER
 AND T.{date_col} >= S.VALID_FROM
 AND (S.VALID_TO IS NULL OR T.{date_col} <= S.VALID_TO)
"""


def make_views(client):
    """(Re)make each sector view whose source table or view exists."""
    from google.api_core.exceptions import NotFound
    made, missing = [], []
    for view, source, date_col in VIEWS:
        try:
            client.get_table(f"{PROJECT_ID}.{DATASET_ID}.{source}")
        except NotFound:
            missing.append(source)
            continue
        client.query(view_sql(view, source, date_col)).result()
        made.append(view)
    if missing:
        print(f"Views skipped (source not created yet): {', '.join(missing)}")
    return made, missing


# ---------------------------------------------------------------------------
# History logic
# ---------------------------------------------------------------------------

def plan_changes(found, current, today, source, load_ts):
    """found: {isin: (stock, classification)}. Returns (new rows, ISINs whose
    current row must be closed). Unchanged stocks produce nothing."""
    new_rows, close = [], []
    for isin, (stock, cls) in found.items():
        old = current.get(isin)
        if old and all(old.get(lv) == cls.get(lv) for lv in LEVELS):
            continue
        if old:
            close.append(isin)
        new_rows.append({
            "ISIN_NUMBER": isin, "SYMBOL": stock.get("SYMBOL"),
            "NAME_OF_COMPANY": stock.get("NAME_OF_COMPANY"),
            **{lv: cls.get(lv) for lv in LEVELS},
            "VALID_FROM": today if old else FIRST_VALID_FROM,
            "VALID_TO": None, "IS_CURRENT": True, "SOURCE": source, "LOAD_TIMESTAMP": load_ts,
        })
    return new_rows, close


def save_changes(client, new_rows, close, today):
    """Close old rows and add new ones in one transaction."""
    if not new_rows:
        return
    from google.cloud import bigquery
    staging = f"{PROJECT_ID}.{DATASET_ID}._staging_{uuid.uuid4().hex[:12]}"
    data = [{k: (v.isoformat(sep=" ") if isinstance(v, datetime)
                 else v.isoformat() if isinstance(v, date) else v) for k, v in r.items()}
            for r in new_rows]
    client.load_table_from_json(data, staging, job_config=bigquery.LoadJobConfig(
        schema=[bigquery.SchemaField(n, k) for n, k, _ in COLUMNS],
        write_disposition="WRITE_TRUNCATE")).result()
    try:
        query(client,
              f"BEGIN TRANSACTION; "
              f"UPDATE `{SECTOR_TABLE}` SET VALID_TO = DATE_SUB(@d, INTERVAL 1 DAY), IS_CURRENT = FALSE "
              f"WHERE IS_CURRENT AND ISIN_NUMBER IN UNNEST(@close); "
              f"INSERT INTO `{SECTOR_TABLE}` ({COLS}) SELECT {COLS} FROM `{staging}`; "
              f"COMMIT TRANSACTION;", d=today, close=close)
    finally:
        client.delete_table(staging, not_found_ok=True)


def apply(client, found, total, source, today, load_ts):
    current = current_rows(client)
    new_rows, close = plan_changes(found, current, today, source, load_ts)
    save_changes(client, new_rows, close, today)
    first = len(new_rows) - len(close)
    return (f"{len(found)} of {total} stocks classified; {first} classified for the first time, "
            f"{len(close)} changed, {len(found) - len(new_rows)} unchanged.")


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def run_refresh(symbols=None, nse=None, client=None):
    client = client or bq()
    nse = nse or Nse()
    ensure_table(client)
    stocks = load_stocks(client, symbols)
    load_ts = now_ist()
    found, unclassified, failed = {}, [], []
    print(f"Sector refresh: {len(stocks)} stocks")
    for i, s in enumerate(stocks, 1):
        try:
            cls = nse.classification(s["SYMBOL"])
            if cls:
                found[s["ISIN_NUMBER"]] = (s, cls)
            else:
                unclassified.append(s["SYMBOL"])
        except Exception as e:  # noqa: BLE001 - one stock failing doesn't stop the rest
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: failed ({e})")
        if i % 250 == 0:
            print(f"  {i}/{len(stocks)} checked, {len(found)} classified")
    if stocks and len(found) < len(stocks) * MIN_CLASSIFIED:
        raise RuntimeError(
            f"Only {len(found)} of {len(stocks)} stocks came back classified ({len(failed)} failed). "
            "NSE may be blocking Google Cloud. Nothing was saved. Use the fallback: run "
            "stock_sector/nse_sector_to_csv.py on your own computer, then load-file the CSV.")
    msg = apply(client, found, len(stocks), "NSE_QUOTE", load_ts.date(), load_ts)
    made, _ = make_views(client)
    msg = (f"Sector refresh: {msg} Not classified by NSE: {len(unclassified)}. "
           f"Failed: {len(failed)}. Views made: {len(made)}.")
    if unclassified:
        print("Not classified: " + ", ".join(unclassified[:100]))
    print(msg)
    return msg


def read_file(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        out = {}
        for r in csv.DictReader(f):
            r = {k.strip().upper(): v for k, v in r.items() if k}
            isin = clean(r.get("ISIN_NUMBER") or r.get("ISIN"))
            cls = {lv: clean(r.get(lv)) for lv in LEVELS}
            if isin and any(cls.values()):
                out[isin] = cls
        return out


def run_load_file(path, client=None):
    client = client or bq()
    ensure_table(client)
    stocks = {s["ISIN_NUMBER"]: s for s in load_stocks(client)}
    rows = read_file(path)
    found = {isin: (stocks.get(isin, {}), cls) for isin, cls in rows.items()}
    load_ts = now_ist()
    msg = apply(client, found, len(rows), "MANUAL_FILE", load_ts.date(), load_ts)
    made, _ = make_views(client)
    msg = f"Sector file: {msg} Views made: {len(made)}."
    print(msg)
    return msg


def main(argv=None):
    p = argparse.ArgumentParser(description="NSE sector classification")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="refresh from NSE (monthly)")
    r.add_argument("--symbols", help="test with a few stocks, e.g. TCS,RELIANCE,INFY")
    f = sub.add_parser("load-file", help="fallback: load a CSV of sectors")
    f.add_argument("path")
    sub.add_parser("views", help="only (re)make the sector views")
    a = p.parse_args(argv)
    if a.cmd == "refresh":
        syms = [x.strip().upper() for x in a.symbols.split(",")] if a.symbols else None
        run_refresh(syms)
    elif a.cmd == "load-file":
        run_load_file(a.path)
    else:
        made, missing = make_views(bq())
        print(f"Views made: {', '.join(made) or 'none'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}")
        sys.exit(1)
