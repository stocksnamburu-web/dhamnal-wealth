"""
NSE daily delivery data (separate job; touches no other code or tables).

Source: NSE's official daily "full bhavcopy with delivery" file,
sec_bhavdata_full_DDMMYYYY.csv, from NSE's archives (one file per trading day).

Dataset dw_kite_market_data, all dates and times IST.
  stocks_daily_delivery_today   latest trading day only, replaced each run
  stocks_daily_delivery_master  from 2020-01-01, append only: a
                                (TRADE_DATE, SYMBOL, SERIES) row is added only
                                if it is not there yet; never updated or deleted
  stocks_daily_full (view)      adjusted Kite prices + these delivery fields,
                                one row per stock per day; stores nothing

ISIN: looked up in the stock list's base master (read only) by symbol and
series, then by symbol, then by previous symbol. Rows with no match are
still stored, with ISIN_NUMBER empty.

Daily run (weekdays 8 PM IST, again at 9 PM in case the file was late):
  skips weekends and days already stored; no file yet = try again later
  (NSE publishes no file on trading holidays). A file whose own date
  (DATE1 column) is not the day asked for is ignored, so a holiday never
  gets a copy of another day's data.
Backfill: every weekday from 2020-01-01, slowly, skipping days already stored.
  Safe to stop and run again: it carries on where it stopped.
"""

import argparse
import csv
import io
import os
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
LOCATION = os.environ.get("BQ_LOCATION", "asia-south1")
DATASET_ID = os.environ.get("DATASET_ID", "dw_kite_market_data")
STOCK_TABLE = os.environ.get(
    "STOCK_TABLE", f"{PROJECT_ID}.dw_nse_kite_first_download.stocks_nse_kite_base_master")

TODAY_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_delivery_today"
MASTER_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_delivery_master"
ADJUSTED_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_price_adjusted"
FULL_VIEW = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_full"

URLS = [
    "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d}.csv",
    "https://archives.nseindia.com/products/content/sec_bhavdata_full_{d}.csv",
]
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*"}
BACKFILL_START = date(2020, 1, 1)
PAUSE_SECONDS = 2.0          # be gentle with NSE's servers during backfill
SAVE_EVERY_DAYS = 20

COLUMNS = [
    ("TRADE_DATE", "DATE", "Trading day"),
    ("ISIN_NUMBER", "STRING", "From the stock list; empty if not matched"),
    ("SYMBOL", "STRING", "NSE symbol on that day"),
    ("SERIES", "STRING", "NSE series, e.g. EQ, BE"),
    ("TTL_TRD_QNTY", "INT64", "Total shares traded"),
    ("TURNOVER_LACS", "FLOAT64", "Total value traded, in lakhs of rupees"),
    ("NO_OF_TRADES", "INT64", "Number of trades"),
    ("DELIV_QTY", "INT64", "Shares actually delivered"),
    ("DELIV_PER", "FLOAT64", "Delivery percentage"),
    ("LOAD_TIMESTAMP", "DATETIME", "When this row was loaded, IST"),
]
KEYS = ["TRADE_DATE", "SYMBOL", "SERIES"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def now_ist():
    return datetime.now(IST).replace(tzinfo=None, microsecond=0)


def as_text(v):
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return v


def number(text, cast=float):
    """'  1,234.5 ' -> 1234.5; '-', '' or junk -> None."""
    t = (text or "").strip().replace(",", "")
    if t in ("", "-"):
        return None
    try:
        return cast(float(t)) if cast is int else cast(t)
    except ValueError:
        return None


def weekdays(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


# ---------------------------------------------------------------------------
# NSE file
# ---------------------------------------------------------------------------

def download(day, session=None):
    """The day's file as text, or None if NSE has no file for that day (yet)."""
    http = session or requests
    for url in URLS:
        try:
            r = http.get(url.format(d=day.strftime("%d%m%Y")), headers=HEADERS, timeout=30)
        except requests.RequestException:
            continue
        if r.status_code == 200 and r.content and b"SYMBOL" in r.content[:200].upper():
            return r.content.decode("utf-8-sig", errors="replace")
    return None


def file_date(text):
    """The trading date written inside the file (DATE1 column, e.g. 08-Dec-2026),
    or None if the file has no such column."""
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().upper().replace(" ", "_") for h in next(reader, [])]
    if "DATE1" not in header:
        return None
    i = header.index("DATE1")
    for row in reader:
        if i < len(row) and row[i].strip():
            return datetime.strptime(row[i].strip(), "%d-%b-%Y").date()
    return None


def parse(text, day, isin_lookup, load_ts):
    """File text -> table rows. Column names are matched loosely, because NSE's
    headers carry spaces and have varied slightly over the years."""
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().upper().replace(" ", "_") for h in next(reader)]
    col = {h: i for i, h in enumerate(header)}

    def pick(*names):
        for n in names:
            if n in col:
                return col[n]
        return None

    idx = {
        "SYMBOL": pick("SYMBOL"), "SERIES": pick("SERIES"),
        "TTL_TRD_QNTY": pick("TTL_TRD_QNTY", "TOTTRDQTY", "TOTAL_TRADED_QUANTITY"),
        "TURNOVER_LACS": pick("TURNOVER_LACS", "TURNOVER_LAKHS"),
        "NO_OF_TRADES": pick("NO_OF_TRADES", "TOTALTRADES"),
        "DELIV_QTY": pick("DELIV_QTY", "DELIVERABLE_QTY"),
        "DELIV_PER": pick("DELIV_PER", "DLY_QT_TO_TRADED_QTY"),
    }
    if idx["SYMBOL"] is None or idx["SERIES"] is None:
        raise ValueError(f"{day}: file layout not recognised: {header}")

    def cell(row, name):
        i = idx[name]
        return row[i] if i is not None and i < len(row) else ""

    rows = []
    for raw in reader:
        if not raw or not cell(raw, "SYMBOL").strip():
            continue
        symbol, series = cell(raw, "SYMBOL").strip(), cell(raw, "SERIES").strip()
        rows.append({
            "TRADE_DATE": day,
            "ISIN_NUMBER": isin_lookup(symbol, series),
            "SYMBOL": symbol, "SERIES": series,
            "TTL_TRD_QNTY": number(cell(raw, "TTL_TRD_QNTY"), int),
            "TURNOVER_LACS": number(cell(raw, "TURNOVER_LACS")),
            "NO_OF_TRADES": number(cell(raw, "NO_OF_TRADES"), int),
            "DELIV_QTY": number(cell(raw, "DELIV_QTY"), int),
            "DELIV_PER": number(cell(raw, "DELIV_PER")),
            "LOAD_TIMESTAMP": load_ts,
        })
    return rows


def make_isin_lookup(stock_rows):
    """Symbol + series -> ISIN, then symbol -> ISIN, then previous symbol -> ISIN."""
    by_pair, by_symbol, by_previous = {}, {}, {}
    for r in stock_rows:
        by_pair[(r["SYMBOL"], r["SERIES"])] = r["ISIN_NUMBER"]
        by_symbol.setdefault(r["SYMBOL"], set()).add(r["ISIN_NUMBER"])
        if r.get("PREVIOUS_SYMBOL"):
            by_previous.setdefault(r["PREVIOUS_SYMBOL"], set()).add(r["ISIN_NUMBER"])

    def lookup(symbol, series):
        if (symbol, series) in by_pair:
            return by_pair[(symbol, series)]
        for table in (by_symbol, by_previous):
            found = table.get(symbol, set())
            if len(found) == 1:
                return next(iter(found))
        return None
    return lookup


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------

def bq():
    from google.cloud import bigquery
    return bigquery.Client(project=PROJECT_ID, location=LOCATION)


def schema():
    from google.cloud import bigquery
    return [bigquery.SchemaField(n, t, description=d) for n, t, d in COLUMNS]


def ensure_tables(client):
    """Create the dataset, both tables and the view if missing. Never drops data."""
    from google.cloud import bigquery
    from google.api_core.exceptions import NotFound
    ds = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    ds.location = LOCATION
    client.create_dataset(ds, exists_ok=True)
    today = bigquery.Table(TODAY_TABLE, schema=schema())
    today.description = "NSE delivery data: latest trading day only."
    client.create_table(today, exists_ok=True)
    master = bigquery.Table(MASTER_TABLE, schema=schema())
    master.description = "NSE delivery data from 2020-01-01, append only."
    master.time_partitioning = bigquery.TimePartitioning(field="TRADE_DATE")
    master.clustering_fields = ["SYMBOL", "SERIES"]
    client.create_table(master, exists_ok=True)
    try:
        client.get_table(ADJUSTED_TABLE)
    except NotFound:
        print("Price table not there yet; the stocks_daily_full view will be made on a later run.")
        return
    client.query(full_view_sql()).result()


def full_view_sql():
    return f"""
CREATE OR REPLACE VIEW `{FULL_VIEW}`
OPTIONS (description = "One row per stock per day: Kite prices adjusted for splits/bonuses + NSE delivery data.")
AS
WITH delivery AS (
  SELECT * FROM `{MASTER_TABLE}`
  WHERE ISIN_NUMBER IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (PARTITION BY TRADE_DATE, ISIN_NUMBER
                             ORDER BY SERIES = 'EQ' DESC, TTL_TRD_QNTY DESC) = 1
)
SELECT
  P.TRADE_DATE, P.ISIN_NUMBER, P.SYMBOL, P.NAME_OF_COMPANY, P.KITE_INSTRUMENT_TOKEN,
  P.OPEN, P.HIGH, P.LOW, P.CLOSE, P.VOLUME,
  D.SERIES, D.TTL_TRD_QNTY, D.TURNOVER_LACS, D.NO_OF_TRADES, D.DELIV_QTY, D.DELIV_PER
FROM `{ADJUSTED_TABLE}` P
LEFT JOIN delivery D USING (TRADE_DATE, ISIN_NUMBER)
"""


def stored_days(client):
    return {r["TRADE_DATE"] for r in client.query(
        f"SELECT DISTINCT TRADE_DATE FROM `{MASTER_TABLE}`").result()}


def stock_rows(client):
    return [dict(r.items()) for r in client.query(
        f"SELECT ISIN_NUMBER, SYMBOL, SERIES, PREVIOUS_SYMBOL FROM `{STOCK_TABLE}`").result()]


def load(client, rows, table, mode):
    from google.cloud import bigquery
    data = [{k: as_text(v) for k, v in r.items()} for r in rows]
    client.load_table_from_json(data, table, job_config=bigquery.LoadJobConfig(
        schema=schema(), write_disposition=mode)).result()


def append_new_only(client, rows):
    """Insert rows whose (TRADE_DATE, SYMBOL, SERIES) is not in the master yet."""
    import uuid
    if not rows:
        return 0
    staging = f"{PROJECT_ID}.{DATASET_ID}._staging_delivery_{uuid.uuid4().hex[:12]}"
    load(client, rows, staging, "WRITE_TRUNCATE")
    try:
        cols = ", ".join(n for n, _, _ in COLUMNS)
        match = " AND ".join(f"M.{k} = S.{k}" for k in KEYS)
        job = client.query(
            f"INSERT INTO `{MASTER_TABLE}` ({cols}) SELECT {cols} FROM `{staging}` S "
            f"WHERE NOT EXISTS (SELECT 1 FROM `{MASTER_TABLE}` M WHERE {match}) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {', '.join('S.' + k for k in KEYS)}) = 1")
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


def refresh_today(client):
    """Today table = the master's latest trading day."""
    cols = ", ".join(n for n, _, _ in COLUMNS)
    client.query(
        f"CREATE OR REPLACE TABLE `{TODAY_TABLE}` AS SELECT {cols} FROM `{MASTER_TABLE}` "
        f"WHERE TRADE_DATE = (SELECT MAX(TRADE_DATE) FROM `{MASTER_TABLE}`)").result()


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def run(start, end, client=None, pause=PAUSE_SECONDS, fetch=download):
    """Load every weekday from start to end that isn't stored yet."""
    client = client or bq()
    ensure_tables(client)
    have = stored_days(client)
    lookup = make_isin_lookup(stock_rows(client))
    todo = [d for d in weekdays(start, end) if d not in have]
    print(f"Delivery data: {len(todo)} day(s) to try between {start} and {end}")

    batch, added, loaded, missing = [], 0, 0, []
    for i, day in enumerate(todo, 1):
        text = fetch(day)
        inside = file_date(text) if text is not None else None
        if text is not None and inside != day:
            # NSE sometimes hands back another day's file (e.g. on a holiday).
            print(f"  {day}: NSE sent the file for {inside}, not this day; skipped")
            text = None
        if text is None:
            missing.append(day)  # holiday, or not published yet
        else:
            batch += parse(text, day, lookup, now_ist())
            loaded += 1
        if batch and (i % SAVE_EVERY_DAYS == 0 or i == len(todo)):
            added += append_new_only(client, batch)
            batch = []
            print(f"  {i}/{len(todo)} days checked, {added} rows added")
        if i < len(todo):
            time.sleep(pause)

    if added:
        refresh_today(client)
    msg = (f"Delivery data: {loaded} day(s) loaded, {added} rows added. "
           f"No file for {len(missing)} day(s) (holidays or not published yet).")
    print(msg)
    return msg


def run_daily(client=None, fetch=download):
    """Scheduled run: today, plus the last week in case a run was missed."""
    today = now_ist().date()
    if today.weekday() >= 5:
        msg = f"Delivery data: {today} is a weekend. Nothing to do."
        print(msg)
        return msg
    return run(today - timedelta(days=7), today, client=client, fetch=fetch)


def make_app():
    from flask import Flask, request
    app = Flask(__name__)

    @app.route("/", methods=["GET", "POST"])
    def daily():
        try:
            d = request.args.get("date")
            if request.args.get("backfill") == "yes":
                return run(BACKFILL_START, now_ist().date()), 200
            if d:
                day = date.fromisoformat(d)
                return run(day, day), 200
            return run_daily(), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"Delivery data failed: {e}", 500

    return app


app = make_app()

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="NSE daily delivery data")
    p.add_argument("--date", help="load one day, e.g. 2026-12-08")
    p.add_argument("--backfill", action="store_true", help="load every day from 2020-01-01")
    a = p.parse_args()
    if a.backfill:
        run(BACKFILL_START, now_ist().date())
    elif a.date:
        day = date.fromisoformat(a.date)
        run(day, day)
    else:
        run_daily()
