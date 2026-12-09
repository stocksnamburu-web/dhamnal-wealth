"""
Daily stock list: NSE equity list + Kite instrument list, merged.

Each run:
  1. Download NSE's equity list (EQUITY_L.csv). One row per ISIN.
  2. Download Kite's NSE instrument list. This gives each stock's
     instrument_token automatically. No daily Kite login is needed for it.
  3. Match them: NSE symbol = Kite trading symbol on NSE
     (EQ series: same symbol; other series: SYMBOL-SERIES, e.g. ABC-BE).
  4. Table 1, stocks_daily_base: replaced with this run's merged list.
  5. Table 2, stocks_daily_log: this run's merged list appended.

All dates and times are India time (IST).
Runs can repeat on the same day; each gets the next RUN_NUMBER.
A short or half file is still saved as it is (the row counts are printed
so it can be spotted).
"""

import csv
import io
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from flask import Flask

IST = ZoneInfo("Asia/Kolkata")

NSE_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
KITE_URL = "https://api.kite.trade/instruments/NSE"

PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
DATASET_ID = os.environ.get("DATASET_ID", "dw_master")
LOCATION = os.environ.get("BQ_LOCATION", "asia-south1")

BASE_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_base"
LOG_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_log"

NSE_HEADERS = {
    "SYMBOL": "SYMBOL",
    "NAME OF COMPANY": "NAME_OF_COMPANY",
    "SERIES": "SERIES",
    "DATE OF LISTING": "DATE_OF_LISTING",
    "PAID UP VALUE": "PAID_UP_VALUE",
    "MARKET LOT": "MARKET_LOT",
    "ISIN NUMBER": "ISIN_NUMBER",
    "FACE VALUE": "FACE_VALUE",
}

KITE_HEADERS = [
    "instrument_token", "exchange_token", "tradingsymbol", "name",
    "tick_size", "lot_size", "instrument_type", "segment", "exchange",
]

# Column order of both tables. The log has one extra column at the end.
COLUMNS = [
    ("RUN_DATE", "DATE", "Run date, IST"),
    ("RUN_NUMBER", "INT64", "1 for the day's first run, 2 for the second, ..."),
    ("RUN_TIMESTAMP", "DATETIME", "When the run started, IST"),
    ("SOURCE", "STRING", "BOTH, NSE_ONLY or KITE_ONLY"),
    ("ISIN_NUMBER", "STRING", "From NSE. Empty for KITE_ONLY rows"),
    ("SYMBOL", "STRING", "NSE symbol"),
    ("NAME_OF_COMPANY", "STRING", "NSE company name"),
    ("SERIES", "STRING", "NSE series, e.g. EQ, BE"),
    ("DATE_OF_LISTING", "DATE", "NSE listing date"),
    ("PAID_UP_VALUE", "FLOAT64", "NSE paid up value"),
    ("MARKET_LOT", "INT64", "NSE market lot"),
    ("FACE_VALUE", "FLOAT64", "NSE face value"),
    ("KITE_TRADINGSYMBOL", "STRING", "Kite trading symbol on NSE"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite's number for the stock, used to fetch prices"),
    ("KITE_EXCHANGE_TOKEN", "STRING", "Exchange's own token, as listed by Kite"),
    ("KITE_NAME", "STRING", "Company name as Kite lists it"),
    ("KITE_TICK_SIZE", "FLOAT64", "Smallest price step"),
    ("KITE_LOT_SIZE", "INT64", "Kite lot size"),
]
LOG_EXTRA = [("LOG_SYNC_TIMESTAMP", "DATETIME", "When the row was added to the log, IST")]

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def now_ist():
    return datetime.now(IST).replace(tzinfo=None, microsecond=0)


def to_date(text):
    """'06-OCT-2008' -> '2008-10-06'. Unreadable -> None."""
    try:
        return datetime.strptime(text.strip(), "%d-%b-%Y").date().isoformat()
    except (ValueError, AttributeError):
        return None


def to_float(text):
    try:
        return float(str(text).strip())
    except (ValueError, TypeError):
        return None


def to_int(text):
    value = to_float(text)
    return int(value) if value is not None else None


def kite_symbol_for(symbol, series):
    """The Kite trading symbol we expect for an NSE symbol and series."""
    return symbol if series == "EQ" else f"{symbol}-{series}"


# ---------------------------------------------------------------------------
# 1. NSE equity list
# ---------------------------------------------------------------------------

def parse_nse(text):
    """NSE CSV text -> list of rows, one per ISIN (same rules as before)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    found = {h.strip(): h for h in (reader.fieldnames or [])}
    missing = [h for h in NSE_HEADERS if h not in found]
    if missing:
        raise ValueError(f"NSE CSV header changed. Missing: {missing}")

    rows_by_isin = {}
    for raw in reader:
        row = {NSE_HEADERS[h]: (raw[found[h]] or "").strip() for h in NSE_HEADERS}
        if not row["ISIN_NUMBER"]:
            continue  # rows without an ISIN are ignored, as before
        rows_by_isin[row["ISIN_NUMBER"]] = row
    return list(rows_by_isin.values())


def download_nse():
    response = requests.get(NSE_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    if response.status_code != 200 or not response.content:
        raise RuntimeError(f"NSE download failed (HTTP {response.status_code})")
    return parse_nse(response.content.decode("utf-8-sig"))


# ---------------------------------------------------------------------------
# 2. Kite instrument list (tokens come from here, automatically)
# ---------------------------------------------------------------------------

def parse_kite(text):
    """Kite instruments CSV -> NSE cash stocks only, keyed by trading symbol."""
    reader = csv.DictReader(io.StringIO(text))
    missing = [h for h in KITE_HEADERS if h not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"Kite instrument list header changed. Missing: {missing}")

    by_symbol = {}
    for raw in reader:
        if raw["exchange"] != "NSE" or raw["segment"] != "NSE" or raw["instrument_type"] != "EQ":
            continue
        by_symbol[raw["tradingsymbol"]] = raw
    return by_symbol


def download_kite():
    headers = {"X-Kite-Version": "3"}
    api_key, token = os.environ.get("KITE_API_KEY"), os.environ.get("KITE_ACCESS_TOKEN")
    if api_key and token:
        headers["Authorization"] = f"token {api_key}:{token}"
    response = requests.get(KITE_URL, headers=headers, timeout=60)
    if response.status_code != 200 or not response.content:
        raise RuntimeError(f"Kite instrument list download failed (HTTP {response.status_code})")
    return parse_kite(response.content.decode("utf-8-sig"))


# ---------------------------------------------------------------------------
# 3. Merge
# ---------------------------------------------------------------------------

def merge(nse_rows, kite_by_symbol, run_date, run_number, run_ts):
    """One row per NSE ISIN, plus one row per Kite stock that NSE does not list."""
    out, used = [], set()

    def kite_part(k):
        if k is None:
            return {c: None for c in ("KITE_TRADINGSYMBOL", "KITE_INSTRUMENT_TOKEN",
                                      "KITE_EXCHANGE_TOKEN", "KITE_NAME",
                                      "KITE_TICK_SIZE", "KITE_LOT_SIZE")}
        return {
            "KITE_TRADINGSYMBOL": k["tradingsymbol"],
            "KITE_INSTRUMENT_TOKEN": to_int(k["instrument_token"]),
            "KITE_EXCHANGE_TOKEN": str(k["exchange_token"]),
            "KITE_NAME": k["name"] or None,
            "KITE_TICK_SIZE": to_float(k["tick_size"]),
            "KITE_LOT_SIZE": to_int(k["lot_size"]),
        }

    stamp = {"RUN_DATE": run_date, "RUN_NUMBER": run_number, "RUN_TIMESTAMP": run_ts}

    for n in nse_rows:
        key = kite_symbol_for(n["SYMBOL"], n["SERIES"])
        k = kite_by_symbol.get(key)
        if k is not None:
            used.add(key)
        out.append({
            **stamp,
            "SOURCE": "BOTH" if k is not None else "NSE_ONLY",
            "ISIN_NUMBER": n["ISIN_NUMBER"],
            "SYMBOL": n["SYMBOL"],
            "NAME_OF_COMPANY": n["NAME_OF_COMPANY"],
            "SERIES": n["SERIES"],
            "DATE_OF_LISTING": to_date(n["DATE_OF_LISTING"]),
            "PAID_UP_VALUE": to_float(n["PAID_UP_VALUE"]),
            "MARKET_LOT": to_int(n["MARKET_LOT"]),
            "FACE_VALUE": to_float(n["FACE_VALUE"]),
            **kite_part(k),
        })

    for symbol in sorted(set(kite_by_symbol) - used):
        out.append({
            **stamp,
            "SOURCE": "KITE_ONLY",
            "ISIN_NUMBER": None, "SYMBOL": None, "NAME_OF_COMPANY": None,
            "SERIES": None, "DATE_OF_LISTING": None, "PAID_UP_VALUE": None,
            "MARKET_LOT": None, "FACE_VALUE": None,
            **kite_part(kite_by_symbol[symbol]),
        })
    return out


def counts(rows):
    c = {"BOTH": 0, "NSE_ONLY": 0, "KITE_ONLY": 0}
    for r in rows:
        c[r["SOURCE"]] += 1
    return c


# ---------------------------------------------------------------------------
# 4 and 5. BigQuery
# ---------------------------------------------------------------------------

def schema(extra=()):
    from google.cloud import bigquery
    return [bigquery.SchemaField(n, t, description=d) for n, t, d in [*COLUMNS, *extra]]


def ensure_tables(client):
    from google.cloud import bigquery
    dataset = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    dataset.location = LOCATION
    client.create_dataset(dataset, exists_ok=True)

    base = bigquery.Table(BASE_TABLE, schema=schema())
    base.description = "Latest run only: NSE equity list merged with Kite NSE instruments."
    client.create_table(base, exists_ok=True)

    log = bigquery.Table(LOG_TABLE, schema=schema(LOG_EXTRA))
    log.description = "Every run, appended: NSE equity list merged with Kite NSE instruments."
    log.time_partitioning = bigquery.TimePartitioning(field="RUN_DATE")
    log.clustering_fields = ["ISIN_NUMBER", "SYMBOL"]
    client.create_table(log, exists_ok=True)


def next_run_number(client, run_date):
    from google.cloud import bigquery
    job = client.query(
        f"SELECT IFNULL(MAX(RUN_NUMBER), 0) + 1 AS n FROM `{LOG_TABLE}` WHERE RUN_DATE = @d",
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("d", "DATE", run_date)]),
    )
    return list(job.result())[0]["n"]


def save(client, rows, log_ts):
    from google.cloud import bigquery
    as_text = lambda v: v.isoformat(sep=" ") if isinstance(v, datetime) else v
    base_rows = [{k: as_text(v) for k, v in r.items()} for r in rows]
    log_rows = [{**r, "LOG_SYNC_TIMESTAMP": log_ts.isoformat(sep=" ")} for r in base_rows]

    client.load_table_from_json(base_rows, BASE_TABLE, job_config=bigquery.LoadJobConfig(
        schema=schema(), write_disposition="WRITE_TRUNCATE")).result()
    client.load_table_from_json(log_rows, LOG_TABLE, job_config=bigquery.LoadJobConfig(
        schema=schema(LOG_EXTRA), write_disposition="WRITE_APPEND")).result()


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def run():
    from google.cloud import bigquery
    run_ts = now_ist()
    run_date = run_ts.date().isoformat()

    nse_rows = download_nse()
    print(f"NSE: {len(nse_rows)} unique ISINs")
    kite_by_symbol = download_kite()
    print(f"Kite: {len(kite_by_symbol)} NSE cash instruments")

    client = bigquery.Client(project=PROJECT_ID, location=LOCATION)
    ensure_tables(client)
    run_number = next_run_number(client, run_date)

    rows = merge(nse_rows, kite_by_symbol, run_date, run_number, run_ts)
    save(client, rows, now_ist())

    c = counts(rows)
    message = (f"Run {run_number} on {run_date} (IST): {len(rows)} rows saved. "
               f"Matched {c['BOTH']}, NSE only {c['NSE_ONLY']}, Kite only {c['KITE_ONLY']}.")
    print(message)
    return message


@app.route("/", methods=["GET", "POST"])
def handle():
    try:
        return run(), 200
    except Exception as e:  # noqa: BLE001 - report every failure the same way
        print(f"ERROR: {e}")
        return f"Stock list run failed: {e}", 500


if __name__ == "__main__":
    import sys
    if "--once" in sys.argv:
        print(run())
    else:
        app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
