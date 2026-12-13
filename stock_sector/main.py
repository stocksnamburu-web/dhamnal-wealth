"""
Sector for every stock: NSE's 4-level classification, with history.

Runs as a Cloud Run JOB on the 1st of each month (07:00 IST). It only READS the
stock list (dw_nse_kite_first_download.stocks_nse_kite_base_master).

Dataset dw_kite_market_data, all dates IST.

TABLE stock_sector  (one row per ISIN per period; nothing is ever deleted)
  ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY,
  MACRO_SECTOR, SECTOR, INDUSTRY, BASIC_INDUSTRY   NSE's 4 levels
  VALID_FROM, VALID_TO                             VALID_TO empty = current
  IS_CURRENT, SOURCE (BSE, NSE_INDEX or MANUAL_FILE), LOAD_TIMESTAMP

  - A stock's FIRST classification is valid from 1900-01-01, so all its stored
    history gets a sector too.
  - If NSE changes a stock's classification, the old row is closed (VALID_TO =
    the day before) and a new row starts today.
  - A stock NSE does not classify, or that fails, keeps its last known row.
  - If fewer than 1 in 5 stocks come back classified, nothing is saved and
    the job fails, so a bad run can't wipe anything.

VIEWS (sector added by default; matched on ISIN and the row's date, so old
prices show the sector that applied then). Stocks without a sector show
UNCLASSIFIED rather than dropping out.
  stocks_daily_price_with_sector, stocks_daily_price_adjusted_with_sector,
  stocks_daily_delivery_with_sector, stocks_daily_full_with_sector,
  stocks_intraday_snapshot_with_sector, stocks_intraday_1min_with_sector,
  stocks_intraday_2min_with_sector, stocks_intraday_5min_with_sector
  A view is (re)made only when its source table exists; each run checks again.

SOURCES (NSE's own per-stock page blocks Google Cloud, so it is not used here)
  1. BSE, all 4 levels: BSE and NSE use the same classification. BSE's scrip
     list maps each ISIN to its BSE code, then one call per company (about 1 a
     second, about 45 minutes). If BSE refuses 5 times in a row, it is skipped
     for that run and the job says so.
  2. NSE index list files (Nifty 500, Microcap 250, Total Market), from NSE's
     archives like the bhavcopy: the SECTOR level only, about 750 bigger stocks.
     Used only for stocks BSE didn't give, and never replaces a BSE row.
  3. Anything left shows UNCLASSIFIED in the views.
FALLBACK (manual): python3 nse_sector_to_csv.py on your own computer writes
sectors.csv; then  python3 stock_sector/main.py load-file ~/sectors.csv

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

BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BSE_SCRIP_LIST = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
BSE_HEADER = "https://api.bseindia.com/BseIndiaAPI/api/ComHeadernew/w"
BSE_HEADERS = {"User-Agent": BROWSER, "Accept": "application/json, text/plain, */*",
               "Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"}
BSE_PAUSE = 1.0               # be gentle with BSE: about 1 call a second
BSE_MAX_REFUSALS = 5          # this many refusals in a row = BSE is blocking us this run
# BSE field -> our level (BSE and NSE share the same 4-level classification)
BSE_KEYS = {"MACRO_SECTOR": "sector", "SECTOR": "industrynew",
            "INDUSTRY": "igroup", "BASIC_INDUSTRY": "isubgroup"}
NSE_HEADERS = {"User-Agent": BROWSER, "Accept": "text/csv,*/*"}
INDEX_BASES = ["https://nsearchives.nseindia.com/content/indices/",
               "https://archives.nseindia.com/content/indices/",
               "https://www.niftyindices.com/IndexConstituent/"]
INDEX_FILES = ["ind_nifty500list.csv", "ind_niftymicrocap250_list.csv",
               "ind_niftytotalmarket_list.csv"]
FIRST_VALID_FROM = date(1900, 1, 1)
MIN_CLASSIFIED = 0.2          # below this share of stocks, assume every source failed
LEVELS = ("MACRO_SECTOR", "SECTOR", "INDUSTRY", "BASIC_INDUSTRY")
# Full 4-level sources outrank the 1-level index files: a lower-ranked source
# never replaces a stock's row from a higher-ranked one.
SOURCE_RANK = {"BSE": 2, "NSE_QUOTE": 2, "MANUAL_FILE": 2, "NSE_INDEX": 1}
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
    ("SOURCE", "STRING", "BSE (all 4 levels), NSE_INDEX (sector only) or MANUAL_FILE"),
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
# BSE: all 4 levels, per company (BSE and NSE use the same classification)
# ---------------------------------------------------------------------------

class Bse:
    """BSE's public API. The scrip list maps ISIN -> BSE scrip code; the company
    header gives the 4 levels. Stops calling BSE for the run if it starts
    refusing (401/403/429 several times in a row), so a block costs little time."""

    def __init__(self, session=None, pause=BSE_PAUSE):
        self.http = session or requests.Session()
        self.http.headers.update(BSE_HEADERS)
        self.pause = pause
        self.refusals = 0
        self.blocked = False
        self.shown_keys = False

    def _get(self, url, params):
        for attempt in range(3):
            time.sleep(self.pause)
            r = self.http.get(url, params=params, timeout=30)
            if r.status_code in (401, 403, 429):
                self.refusals += 1
                if self.refusals >= BSE_MAX_REFUSALS:
                    self.blocked = True
                    raise RuntimeError(f"BSE refused {self.refusals} times in a row "
                                       f"(last status {r.status_code}); BSE skipped for this run")
                time.sleep(5 * (attempt + 1))
                continue
            if r.status_code in (500, 502, 503, 504):
                time.sleep(2 ** (attempt + 1))
                continue
            r.raise_for_status()
            self.refusals = 0
            return r.json()
        raise RuntimeError(f"BSE kept failing (last status {r.status_code})")

    def scrip_codes(self):
        """{ISIN: BSE scrip code} for active equity scrips."""
        data = self._get(BSE_SCRIP_LIST, {"Group": "", "Scripcode": "", "industry": "",
                                          "segment": "Equity", "status": "Active"})
        rows = data if isinstance(data, list) else (data or {}).get("Table") or []
        out = {}
        for r in rows:
            r = {k.upper(): v for k, v in r.items()}
            isin, code = clean(r.get("ISIN_NUMBER") or r.get("ISIN")), r.get("SCRIP_CD")
            if isin and code:
                out[isin] = str(code).strip()
        return out

    def classification(self, scrip_code):
        data = self._get(BSE_HEADER, {"quotetype": "EQ", "scripcode": scrip_code, "seriesid": ""})
        if not self.shown_keys:     # log the field names once, to make any BSE change easy to spot
            print(f"  BSE header fields: {sorted((data or {}).keys())}")
            self.shown_keys = True
        return parse_bse(data)


def parse_bse(data):
    low = {k.lower(): v for k, v in (data or {}).items()}
    out = {lv: clean(low.get(key)) for lv, key in BSE_KEYS.items()}
    return out if any(out.values()) else None


# ---------------------------------------------------------------------------
# NSE index files (backup: one level, about 750 bigger stocks; same archive
# host as the bhavcopy, so reachable from Google Cloud)
# ---------------------------------------------------------------------------

def index_sectors(session=None):
    """{ISIN: {"SECTOR": industry}} from NSE's index list files."""
    import csv as _csv
    import io
    http = session or requests.Session()
    out = {}
    for name in INDEX_FILES:
        for base in INDEX_BASES:
            try:
                r = http.get(base + name, headers=NSE_HEADERS, timeout=30)
                if r.status_code != 200 or "ISIN" not in r.text[:500]:
                    continue
                for row in _csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))):
                    row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                    isin, ind = clean(row.get("ISIN Code")), clean(row.get("Industry"))
                    if isin and ind:
                        out.setdefault(isin, {"MACRO_SECTOR": None, "SECTOR": ind,
                                              "INDUSTRY": None, "BASIC_INDUSTRY": None})
                break
            except requests.RequestException:
                continue
    return out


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

def plan_changes(found, current, today, load_ts):
    """found: {isin: (stock, classification, source)}. Returns (new rows, ISINs
    whose current row must be closed). Unchanged stocks produce nothing, and a
    lower-ranked source never replaces a higher-ranked one's row."""
    new_rows, close = [], []
    for isin, (stock, cls, source) in found.items():
        old = current.get(isin)
        if old and all(old.get(lv) == cls.get(lv) for lv in LEVELS):
            continue
        if old and SOURCE_RANK.get(source, 0) < SOURCE_RANK.get(old.get("SOURCE"), 0):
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


def apply(client, found, total, today, load_ts):
    current = current_rows(client)
    new_rows, close = plan_changes(found, current, today, load_ts)
    save_changes(client, new_rows, close, today)
    first = len(new_rows) - len(close)
    return (f"{len(found)} of {total} stocks classified; {first} classified for the first time, "
            f"{len(close)} changed, {len(found) - len(new_rows)} unchanged or kept.")


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def bse_classifications(bse, stocks):
    """{isin: classification} from BSE for the stocks it lists. Never raises:
    if BSE refuses, returns what it got and the reason."""
    out, note = {}, ""
    try:
        codes = bse.scrip_codes()
    except Exception as e:  # noqa: BLE001
        return out, 0, f"BSE scrip list not available ({e})"
    listed = [s for s in stocks if s["ISIN_NUMBER"] in codes]
    print(f"BSE lists {len(listed)} of {len(stocks)} stocks (matched on ISIN)")
    for i, s in enumerate(listed, 1):
        try:
            cls = bse.classification(codes[s["ISIN_NUMBER"]])
            if cls:
                out[s["ISIN_NUMBER"]] = cls
        except Exception as e:  # noqa: BLE001
            if bse.blocked:
                note = str(e)
                print(f"  {note}")
                break
            print(f"  {s['SYMBOL']}: BSE failed ({e})")
        if i % 250 == 0:
            print(f"  {i}/{len(listed)} checked on BSE, {len(out)} classified")
    return out, len(listed), note


def run_refresh(symbols=None, bse=None, client=None, session=None):
    client = client or bq()
    bse = bse or Bse()
    ensure_table(client)
    stocks = load_stocks(client, symbols)
    load_ts = now_ist()
    print(f"Sector refresh: {len(stocks)} stocks")

    from_bse, bse_listed, bse_note = bse_classifications(bse, stocks)
    from_index = index_sectors(session)
    print(f"NSE index files: {len(from_index)} stocks with an industry")

    found = {}
    for s in stocks:
        isin = s["ISIN_NUMBER"]
        if isin in from_bse:
            found[isin] = (s, from_bse[isin], "BSE")
        elif isin in from_index:
            found[isin] = (s, from_index[isin], "NSE_INDEX")
    n_bse = sum(1 for v in found.values() if v[2] == "BSE")
    n_idx = len(found) - n_bse
    if stocks and len(found) < len(stocks) * MIN_CLASSIFIED:
        raise RuntimeError(
            f"Only {len(found)} of {len(stocks)} stocks came back classified "
            f"(BSE {n_bse}, NSE index files {n_idx}). {bse_note} Nothing was saved.")
    msg = apply(client, found, len(stocks), load_ts.date(), load_ts)
    made, _ = make_views(client)
    msg = (f"Sector refresh: {msg} All 4 levels from BSE: {n_bse} (BSE lists {bse_listed}). "
           f"Sector only from NSE index files: {n_idx}. "
           f"Unclassified: {len(stocks) - len(found)}. {bse_note} Views made: {len(made)}.")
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
    found = {isin: (stocks.get(isin, {}), cls, "MANUAL_FILE") for isin, cls in rows.items()}
    load_ts = now_ist()
    msg = apply(client, found, len(rows), load_ts.date(), load_ts)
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
