"""
Daily stock list: NSE equity list + Kite instrument list.

Each run:
  1. Download NSE's equity list (EQUITY_L.csv). One row per ISIN.
  2. Download Kite's NSE instrument list. Each stock's instrument token
     comes from here, automatically.
  3. Match them: NSE symbol = Kite trading symbol on NSE
     (EQ series: same symbol; other series: SYMBOL-SERIES, e.g. ABC-BE).
  4. stocks_nse_kite_download_master: replaced with this run's list.
  5. stocks_nse_kite_download_log:    this run's list appended.
  6. stocks_nse_kite_base_master:     one row per ISIN, kept forever.
     Same rules as damnal_api_base_master, plus the Kite token:
       - new ISIN            -> new row, all change flags "no"
       - symbol changed      -> SYMBOL_CHANGED, SYMBOL_CHANGE_DATE, PREVIOUS_SYMBOL
       - name changed        -> COMPANY_NAME_CHANGED, ..._DATE, PREVIOUS_COMPANY_NAME
       - Kite token changed  -> KITE_TOKEN_CHANGED, ..._DATE, PREVIOUS_KITE_TOKEN
       - flags never reset
       - an ISIN missing from today's NSE file is kept as it was
       - Kite-only rows (no ISIN) are not added here

All dates and times are India time (IST). Tables are created if missing,
never dropped.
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
DATASET_ID = os.environ.get("DATASET_ID", "dw_nse_kite_first_download")
LOCATION = os.environ.get("BQ_LOCATION", "asia-south1")
API_KEY_SECRET = os.environ.get("KITE_API_KEY_SECRET", "kite-api-key")
ACCESS_TOKEN_SECRET = os.environ.get("KITE_ACCESS_TOKEN_SECRET", "kite-access-token")

MASTER_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_nse_kite_download_master"
LOG_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_nse_kite_download_log"
BASE_TABLE = f"{PROJECT_ID}.{DATASET_ID}.stocks_nse_kite_base_master"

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

# (name, BigQuery type, description)
MASTER_COLUMNS = [
    ("DOWNLOAD_DATE", "DATE", "Download date, IST"),
    ("DOWNLOAD_TIMESTAMP", "DATETIME", "Download time, IST"),
    ("ISIN_NUMBER", "STRING", "From NSE. Empty for KITE_ONLY rows"),
    ("SYMBOL", "STRING", "NSE symbol"),
    ("NAME_OF_COMPANY", "STRING", "NSE company name"),
    ("SERIES", "STRING", "NSE series, e.g. EQ, BE"),
    ("DATE_OF_LISTING", "DATE", "NSE listing date"),
    ("PAID_UP_VALUE", "FLOAT64", "NSE paid up value"),
    ("MARKET_LOT", "INT64", "NSE market lot"),
    ("FACE_VALUE", "FLOAT64", "NSE face value"),
    ("SOURCE", "STRING", "BOTH, NSE_ONLY or KITE_ONLY"),
    ("KITE_TRADINGSYMBOL", "STRING", "Kite trading symbol on NSE"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite's number for the stock, used to fetch prices"),
    ("KITE_EXCHANGE_TOKEN", "STRING", "Exchange's own token, as listed by Kite"),
    ("KITE_NAME", "STRING", "Company name as Kite lists it"),
    ("KITE_TICK_SIZE", "FLOAT64", "Smallest price step"),
    ("KITE_LOT_SIZE", "INT64", "Kite lot size"),
]
LOG_COLUMNS = MASTER_COLUMNS + [
    ("LOG_SYNC_DATE", "DATE", "When the row was added to the log, IST"),
    ("LOG_SYNC_TIMESTAMP", "DATETIME", "When the row was added to the log, IST"),
]
BASE_COLUMNS = [
    ("ISIN_NUMBER", "STRING", "The stock. One row per ISIN, kept forever"),
    ("SYMBOL", "STRING", "Latest NSE symbol"),
    ("NAME_OF_COMPANY", "STRING", "Latest NSE company name"),
    ("SERIES", "STRING", "Latest NSE series"),
    ("DATE_OF_LISTING", "DATE", "NSE listing date"),
    ("PAID_UP_VALUE", "FLOAT64", "NSE paid up value"),
    ("MARKET_LOT", "INT64", "NSE market lot"),
    ("FACE_VALUE", "FLOAT64", "NSE face value"),
    ("SYMBOL_CHANGED", "BOOL", "Yes once the symbol has ever changed. Never resets"),
    ("SYMBOL_CHANGE_DATE", "DATE", "Date of the latest symbol change"),
    ("PREVIOUS_SYMBOL", "STRING", "Symbol before the latest change"),
    ("COMPANY_NAME_CHANGED", "BOOL", "Yes once the name has ever changed. Never resets"),
    ("COMPANY_NAME_CHANGE_DATE", "DATE", "Date of the latest name change"),
    ("PREVIOUS_COMPANY_NAME", "STRING", "Name before the latest change"),
    ("KITE_TRADINGSYMBOL", "STRING", "Latest Kite trading symbol"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Latest Kite instrument token"),
    ("KITE_TOKEN_CHANGED", "BOOL", "Yes once the Kite token has ever changed. Never resets"),
    ("KITE_TOKEN_CHANGE_DATE", "DATE", "Date of the latest Kite token change"),
    ("PREVIOUS_KITE_TOKEN", "INT64", "Kite token before the latest change"),
    ("ON_KITE", "BOOL", "Matched on Kite in the latest download that listed this ISIN"),
    ("LAST_SYNC_DATE", "DATE", "Last download that listed this ISIN, IST"),
    ("LAST_SYNC_TIMESTAMP", "DATETIME", "Last download that listed this ISIN, IST"),
]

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


def as_text(value):
    """Dates and times as text, for loading into BigQuery."""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def kite_symbol_for(symbol, series):
    """The Kite trading symbol we expect for an NSE symbol and series."""
    return symbol if series == "EQ" else f"{symbol}-{series}"


# ---------------------------------------------------------------------------
# 1. NSE equity list
# ---------------------------------------------------------------------------

def parse_nse(text):
    """NSE CSV text -> list of rows, one per ISIN (same rules as before)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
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

def read_secret(name):
    """Latest value of a Secret Manager secret, or None if it can't be read."""
    try:
        from google.cloud import secretmanager
        client = secretmanager.SecretManagerServiceClient()
        path = f"projects/{PROJECT_ID}/secrets/{name}/versions/latest"
        return client.access_secret_version(name=path).payload.data.decode().strip()
    except Exception as e:  # noqa: BLE001 - a missing secret is not fatal here
        print(f"Secret {name} not read: {type(e).__name__}")
        return None


def parse_kite(text):
    """Kite instruments CSV -> NSE cash stocks only, keyed by trading symbol."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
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
    """Kite's NSE instrument list. The API key comes from Secret Manager.
    Kite only accepts the key together with that day's login token, so the
    key is sent when both are available; the list also downloads without."""
    headers = {"X-Kite-Version": "3"}
    api_key = read_secret(API_KEY_SECRET)
    access_token = read_secret(ACCESS_TOKEN_SECRET) if api_key else None
    if api_key and access_token:
        headers["Authorization"] = f"token {api_key}:{access_token}"
    response = requests.get(KITE_URL, headers=headers, timeout=60)
    if response.status_code != 200 or not response.content:
        raise RuntimeError(f"Kite instrument list download failed (HTTP {response.status_code})")
    return parse_kite(response.content.decode("utf-8-sig"))


# ---------------------------------------------------------------------------
# 3. Match NSE and Kite -> rows for the download master and log
# ---------------------------------------------------------------------------

def kite_fields(k):
    if k is None:
        return {"KITE_TRADINGSYMBOL": None, "KITE_INSTRUMENT_TOKEN": None,
                "KITE_EXCHANGE_TOKEN": None, "KITE_NAME": None,
                "KITE_TICK_SIZE": None, "KITE_LOT_SIZE": None}
    return {
        "KITE_TRADINGSYMBOL": k["tradingsymbol"],
        "KITE_INSTRUMENT_TOKEN": to_int(k["instrument_token"]),
        "KITE_EXCHANGE_TOKEN": str(k["exchange_token"]),
        "KITE_NAME": k["name"] or None,
        "KITE_TICK_SIZE": to_float(k["tick_size"]),
        "KITE_LOT_SIZE": to_int(k["lot_size"]),
    }


def merge(nse_rows, kite_by_symbol, download_ts):
    """One row per NSE ISIN, plus one row per Kite stock that NSE does not list."""
    stamp = {"DOWNLOAD_DATE": download_ts.date().isoformat(), "DOWNLOAD_TIMESTAMP": download_ts}
    out, used = [], set()

    for n in nse_rows:
        key = kite_symbol_for(n["SYMBOL"], n["SERIES"])
        k = kite_by_symbol.get(key)
        if k is not None:
            used.add(key)
        out.append({
            **stamp,
            "ISIN_NUMBER": n["ISIN_NUMBER"],
            "SYMBOL": n["SYMBOL"],
            "NAME_OF_COMPANY": n["NAME_OF_COMPANY"],
            "SERIES": n["SERIES"],
            "DATE_OF_LISTING": to_date(n["DATE_OF_LISTING"]),
            "PAID_UP_VALUE": to_float(n["PAID_UP_VALUE"]),
            "MARKET_LOT": to_int(n["MARKET_LOT"]),
            "FACE_VALUE": to_float(n["FACE_VALUE"]),
            "SOURCE": "BOTH" if k is not None else "NSE_ONLY",
            **kite_fields(k),
        })

    for symbol in sorted(set(kite_by_symbol) - used):
        out.append({
            **stamp,
            "ISIN_NUMBER": None, "SYMBOL": None, "NAME_OF_COMPANY": None,
            "SERIES": None, "DATE_OF_LISTING": None, "PAID_UP_VALUE": None,
            "MARKET_LOT": None, "FACE_VALUE": None,
            "SOURCE": "KITE_ONLY",
            **kite_fields(kite_by_symbol[symbol]),
        })
    return out


def counts(rows):
    c = {"BOTH": 0, "NSE_ONLY": 0, "KITE_ONLY": 0}
    for r in rows:
        c[r["SOURCE"]] += 1
    return c


# ---------------------------------------------------------------------------
# 6. Base master: one row per ISIN, forever (damnal_api_base_master rules)
# ---------------------------------------------------------------------------

def update_base(existing_rows, merged_rows, sync_ts):
    """existing_rows: current base master rows (dicts). Returns the new full table."""
    sync_date = sync_ts.date().isoformat()
    base = {r["ISIN_NUMBER"]: dict(r) for r in existing_rows}  # keep every existing ISIN

    for row in merged_rows:
        isin = row["ISIN_NUMBER"]
        if not isin:
            continue  # Kite-only rows have no ISIN: not in the base master
        on_kite = row["SOURCE"] == "BOTH"
        token = row["KITE_INSTRUMENT_TOKEN"]
        old = base.get(isin)

        if old is None:  # new ISIN = new stock
            base[isin] = {
                "ISIN_NUMBER": isin,
                "SYMBOL": row["SYMBOL"], "NAME_OF_COMPANY": row["NAME_OF_COMPANY"],
                "SERIES": row["SERIES"], "DATE_OF_LISTING": row["DATE_OF_LISTING"],
                "PAID_UP_VALUE": row["PAID_UP_VALUE"], "MARKET_LOT": row["MARKET_LOT"],
                "FACE_VALUE": row["FACE_VALUE"],
                "SYMBOL_CHANGED": False, "SYMBOL_CHANGE_DATE": None, "PREVIOUS_SYMBOL": None,
                "COMPANY_NAME_CHANGED": False, "COMPANY_NAME_CHANGE_DATE": None,
                "PREVIOUS_COMPANY_NAME": None,
                "KITE_TRADINGSYMBOL": row["KITE_TRADINGSYMBOL"],
                "KITE_INSTRUMENT_TOKEN": token,
                "KITE_TOKEN_CHANGED": False, "KITE_TOKEN_CHANGE_DATE": None,
                "PREVIOUS_KITE_TOKEN": None,
                "ON_KITE": on_kite,
                "LAST_SYNC_DATE": sync_date, "LAST_SYNC_TIMESTAMP": sync_ts,
            }
            continue

        # Symbol change
        if old["SYMBOL"] != row["SYMBOL"]:
            old["SYMBOL_CHANGED"] = True
            old["SYMBOL_CHANGE_DATE"] = sync_date
            old["PREVIOUS_SYMBOL"] = old["SYMBOL"]
        # Company name change
        if old["NAME_OF_COMPANY"] != row["NAME_OF_COMPANY"]:
            old["COMPANY_NAME_CHANGED"] = True
            old["COMPANY_NAME_CHANGE_DATE"] = sync_date
            old["PREVIOUS_COMPANY_NAME"] = old["NAME_OF_COMPANY"]
        # Kite token change (only when both the old and new token are known)
        if token is not None and old["KITE_INSTRUMENT_TOKEN"] is not None \
                and old["KITE_INSTRUMENT_TOKEN"] != token:
            old["KITE_TOKEN_CHANGED"] = True
            old["KITE_TOKEN_CHANGE_DATE"] = sync_date
            old["PREVIOUS_KITE_TOKEN"] = old["KITE_INSTRUMENT_TOKEN"]

        # Latest NSE values
        for col in ("SYMBOL", "NAME_OF_COMPANY", "SERIES", "DATE_OF_LISTING",
                    "PAID_UP_VALUE", "MARKET_LOT", "FACE_VALUE"):
            old[col] = row[col]
        # Latest Kite values; when not on Kite today, the last known token stays
        if on_kite:
            old["KITE_TRADINGSYMBOL"] = row["KITE_TRADINGSYMBOL"]
            old["KITE_INSTRUMENT_TOKEN"] = token
        old["ON_KITE"] = on_kite
        old["LAST_SYNC_DATE"] = sync_date
        old["LAST_SYNC_TIMESTAMP"] = sync_ts

    return list(base.values())


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------

def schema(columns):
    from google.cloud import bigquery
    return [bigquery.SchemaField(n, t, description=d) for n, t, d in columns]


def ensure_tables(client):
    """Create the dataset and the three tables if missing. Never drops anything."""
    from google.cloud import bigquery
    dataset = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    dataset.location = LOCATION
    client.create_dataset(dataset, exists_ok=True)

    master = bigquery.Table(MASTER_TABLE, schema=schema(MASTER_COLUMNS))
    master.description = "Latest download only: NSE equity list matched with Kite NSE instruments."
    client.create_table(master, exists_ok=True)

    log = bigquery.Table(LOG_TABLE, schema=schema(LOG_COLUMNS))
    log.description = "Every download, appended: NSE equity list matched with Kite NSE instruments."
    log.time_partitioning = bigquery.TimePartitioning(field="DOWNLOAD_DATE")
    log.clustering_fields = ["ISIN_NUMBER", "SYMBOL"]
    client.create_table(log, exists_ok=True)

    base = bigquery.Table(BASE_TABLE, schema=schema(BASE_COLUMNS))
    base.description = "One row per ISIN, kept forever, with symbol, name and Kite token change tracking."
    client.create_table(base, exists_ok=True)


def read_base(client):
    cols = ", ".join(n for n, _, _ in BASE_COLUMNS)
    return [dict(r.items()) for r in client.query(f"SELECT {cols} FROM `{BASE_TABLE}`").result()]


def load(client, rows, table, columns, mode):
    from google.cloud import bigquery
    data = [{k: as_text(v) for k, v in r.items()} for r in rows]
    client.load_table_from_json(data, table, job_config=bigquery.LoadJobConfig(
        schema=schema(columns), write_disposition=mode)).result()


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def run():
    from google.cloud import bigquery
    download_ts = now_ist()

    nse_rows = download_nse()
    print(f"NSE: {len(nse_rows)} unique ISINs")
    kite_by_symbol = download_kite()
    print(f"Kite: {len(kite_by_symbol)} NSE cash instruments")
    rows = merge(nse_rows, kite_by_symbol, download_ts)

    client = bigquery.Client(project=PROJECT_ID, location=LOCATION)
    ensure_tables(client)

    # Download master: this download only
    load(client, rows, MASTER_TABLE, MASTER_COLUMNS, "WRITE_TRUNCATE")
    # Download log: appended
    log_ts = now_ist()
    log_rows = [{**r, "LOG_SYNC_DATE": log_ts.date().isoformat(), "LOG_SYNC_TIMESTAMP": log_ts}
                for r in rows]
    load(client, log_rows, LOG_TABLE, LOG_COLUMNS, "WRITE_APPEND")
    # Base master: every ISIN ever, updated
    base_rows = update_base(read_base(client), rows, now_ist())
    load(client, base_rows, BASE_TABLE, BASE_COLUMNS, "WRITE_TRUNCATE")

    c = counts(rows)
    message = (f"Download {download_ts} IST: {len(rows)} rows. "
               f"Matched {c['BOTH']}, NSE only {c['NSE_ONLY']}, Kite only {c['KITE_ONLY']}. "
               f"Base master: {len(base_rows)} ISINs.")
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
