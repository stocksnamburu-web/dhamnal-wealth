"""
Kite market data: daily prices and intraday snapshots.

A separate job from the stock list. It only READS the stock list
(dw_nse_kite_first_download.stocks_nse_kite_base_master, rows with ON_KITE = yes)
and never changes it.

Dataset dw_kite_market_data, all dates and times IST.

DAILY PRICES (Kite historical API, one candle per day)
  stocks_daily_price_today   latest trading day only, replaced each run
  stocks_daily_price_master  one row per (TRADE_DATE, ISIN_NUMBER), raw prices
                             (not adjusted for splits). Never deleted.
  Normal run:   fetches the last 10 days for each stock, adds the missing days,
                and CORRECTS days already stored when Kite's values differ.
                Why: at 5 PM Kite's close for the same day can still be
                provisional; Kite's final close appears the next day, and the
                next run puts it in. Rows of a stock that just had a split or
                bonus are never corrected (Kite's history is adjusted then).
  Backfill run: for each stock, starts the day after its last stored date
                (its "bookmark"), or 2020-01-01 if it has none.

INTRADAY SNAPSHOTS (Kite quote API, scheduled at 09:30, 12:00, 14:00, 15:15)
  The slot is decided by the clock when the job runs, never trusted blindly:
    - within 10 minutes after a scheduled slot time: that slot (e.g. "09:30")
    - any other time in market hours (09:15 to 15:30): the minute it ran, "11:42"
    - after the close on a trading day: "CLOSE" (the day's closing quotes);
      running it again replaces the CLOSE rows
    - before 09:15: nothing is saved
  So a late or manual run can never save closing prices under "09:30".
  stocks_intraday_snapshot_today   today's slots only; cleared when a new day
                                   starts; running a slot again replaces that slot
  stocks_intraday_snapshot_master  a (TRADE_DATE, SNAPSHOT_SLOT, ISIN_NUMBER) row
                                   is added only if not there yet (CLOSE: replaced)

Both need the day's Kite login token (see login.py).

SPLITS AND BONUSES (handled like Zerodha: prices adjusted for splits and
bonuses, not dividends)
  stocks_daily_price_adjusted  same columns as the master; always matches
                               Kite's adjusted history
  stocks_corporate_action_log  one row each time a split/bonus is detected
  The master keeps raw prices. Every new day is also added to the adjusted
  table. A split/bonus is recognised only when every stored day before some
  date differs from Kite by the SAME ratio (at least 2 days, ratios within
  0.5% of each other, more than 1% away from 1). A single day that differs
  (a provisional close corrected by Kite) is just corrected, not a split.
  For a real split the stock's full history is pulled again and replaces that
  stock's rows in the adjusted table only, and the event is logged.
  Reloads stop after RELOAD_BUDGET_MINUTES; the rest are picked up next run.
  The today table is rebuilt BEFORE the reloads, so a slow run never leaves it
  stale.

CATCH-UP AFTER MISSED LOGINS (/catchup, scheduled every evening, weekends too)
  Looks at the last 30 days for trading days the master is missing (fewer
  than 95% of the stock list). If there are none, it stops at once (no Kite
  call). If there are, and today's Kite login is valid, it runs the normal
  daily job with a window reaching back to the first missing day, so those
  days are added and the rest are re-checked. With no valid login it just
  says so; the next evening's run tries again. Safe to repeat.

HOLIDAYS
  Nothing runs on weekends or on NSE trading holidays (nse_holidays.csv, from
  NSE's yearly holiday circular; add the next year when NSE publishes it).
  Snapshots also check the quotes themselves: if most stocks have not traded
  today, nothing is saved.

Test mode: --symbols TCS,RELIANCE,INFY  and, for daily prices, --date 2026-12-08.
"""

import argparse
import os
import time
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
KITE_API = "https://api.kite.trade"

PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
LOCATION = os.environ.get("BQ_LOCATION", "asia-south1")
DATASET_ID = os.environ.get("DATASET_ID", "dw_kite_market_data")
STOCK_TABLE = os.environ.get(
    "STOCK_TABLE", f"{PROJECT_ID}.dw_nse_kite_first_download.stocks_nse_kite_base_master")
API_KEY_SECRET = os.environ.get("KITE_API_KEY_SECRET", "kite-api-key")
ACCESS_TOKEN_SECRET = os.environ.get("KITE_ACCESS_TOKEN_SECRET", "kite-access-token")

DAILY_TODAY = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_price_today"
DAILY_MASTER = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_price_master"
DAILY_ADJUSTED = f"{PROJECT_ID}.{DATASET_ID}.stocks_daily_price_adjusted"
CA_LOG = f"{PROJECT_ID}.{DATASET_ID}.stocks_corporate_action_log"
SNAP_TODAY = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_snapshot_today"
SNAP_MASTER = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_snapshot_master"

BACKFILL_START = date(2020, 1, 1)
NORMAL_WINDOW_DAYS = 10
SLOTS = ("09:30", "12:00", "14:00", "15:15")
CLOSE_SLOT = "CLOSE"
SLOT_GRACE_MINUTES = 10       # a run this soon after a slot time counts as that slot
MARKET_OPEN, MARKET_CLOSE = (9, 15), (15, 30)
RELOAD_BUDGET_MINUTES = 20    # split reloads stop after this; the rest go next run
STAGING_EXPIRY_HOURS = 24
CATCHUP_LOOKBACK_DAYS = 30    # catch-up looks this far back for missing trading days
CATCHUP_MIN_COVERAGE = 0.95   # a day with fewer stocks than this share counts as missing     # a staging table left by a killed run deletes itself
MAX_DAYS_PER_CALL = 1999      # Kite: at most 2000 days of daily candles per call
HIST_PAUSE = 0.35             # Kite: 3 historical calls a second
QUOTE_PAUSE = 1.1             # Kite: 1 quote call a second
QUOTES_PER_CALL = 250
ADJUST_TOLERANCE = 0.01       # a split moves stored closes by more than 1% ...
SPLIT_RATIO_SPREAD = 0.005    # ... and by the same ratio on every day (within 0.5%)
COMPARE_FIELDS = ("OPEN", "HIGH", "LOW", "CLOSE", "VOLUME", "OI")
HOLIDAY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nse_holidays.csv")

CHANGE_COLUMNS = [
    ("SYMBOL_CHANGED", "BOOL", "From the stock list: symbol has ever changed"),
    ("PREVIOUS_SYMBOL", "STRING", "From the stock list"),
    ("COMPANY_NAME_CHANGED", "BOOL", "From the stock list: name has ever changed"),
    ("PREVIOUS_COMPANY_NAME", "STRING", "From the stock list"),
    ("KITE_TOKEN_CHANGED", "BOOL", "From the stock list: Kite token has ever changed"),
    ("PREVIOUS_KITE_TOKEN", "INT64", "From the stock list"),
]

DAILY_COLUMNS = [
    ("TRADE_DATE", "DATE", "Trading day"),
    ("ISIN_NUMBER", "STRING", "The stock"),
    ("SYMBOL", "STRING", "NSE symbol when loaded"),
    ("NAME_OF_COMPANY", "STRING", "Company name when loaded"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite token used"),
    ("OPEN", "FLOAT64", ""), ("HIGH", "FLOAT64", ""), ("LOW", "FLOAT64", ""),
    ("CLOSE", "FLOAT64", ""), ("VOLUME", "INT64", ""),
    ("OI", "INT64", "Open interest (empty or 0 for cash stocks)"),
    *CHANGE_COLUMNS,
    ("LOAD_TIMESTAMP", "DATETIME", "When this row was loaded, IST"),
]

CA_COLUMNS = [
    ("DETECTED_DATE", "DATE", "Run date when the change was found, IST"),
    ("ISIN_NUMBER", "STRING", "The stock"),
    ("SYMBOL", "STRING", "NSE symbol"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite token"),
    ("COMPARE_DATE", "DATE", "Trading day used to compare"),
    ("OLD_CLOSE", "FLOAT64", "Close stored in the adjusted table before"),
    ("NEW_CLOSE", "FLOAT64", "Close Kite gives now"),
    ("DETECTED_RATIO", "FLOAT64", "OLD_CLOSE / NEW_CLOSE, e.g. 2.0 for a 1:1 bonus or 2-for-1 split"),
    ("ROWS_RELOADED", "INT64", "Days reloaded into the adjusted table"),
    ("LOAD_TIMESTAMP", "DATETIME", "IST"),
]

DEPTH_COLUMNS = []
for side in ("BID", "ASK"):
    for i in range(1, 6):
        DEPTH_COLUMNS += [(f"{side}_{i}_PRICE", "FLOAT64", ""),
                          (f"{side}_{i}_QTY", "INT64", ""),
                          (f"{side}_{i}_ORDERS", "INT64", "")]

SNAP_COLUMNS = [
    ("TRADE_DATE", "DATE", "Trading day, IST"),
    ("SNAPSHOT_SLOT", "STRING", "09:30, 12:00, 14:00, 15:15; HH:MM for other runs in "
                                "market hours; CLOSE after the close"),
    ("SNAPSHOT_TIME", "DATETIME", "When the snapshot was taken, IST"),
    ("ISIN_NUMBER", "STRING", "The stock"),
    ("SYMBOL", "STRING", "NSE symbol"),
    ("NAME_OF_COMPANY", "STRING", "Company name"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite token"),
    ("KITE_TIMESTAMP", "DATETIME", "Kite's time for this quote, IST"),
    ("LAST_TRADE_TIME", "DATETIME", "Time of the last trade, IST"),
    ("LAST_PRICE", "FLOAT64", ""), ("LAST_QUANTITY", "INT64", ""),
    ("DAY_OPEN", "FLOAT64", ""), ("DAY_HIGH", "FLOAT64", ""), ("DAY_LOW", "FLOAT64", ""),
    ("PREV_CLOSE", "FLOAT64", "Previous day's close"),
    ("NET_CHANGE", "FLOAT64", ""), ("VOLUME", "INT64", ""), ("AVERAGE_PRICE", "FLOAT64", ""),
    ("BUY_QUANTITY", "INT64", "Total pending buy quantity"),
    ("SELL_QUANTITY", "INT64", "Total pending sell quantity"),
    ("UPPER_CIRCUIT_LIMIT", "FLOAT64", ""), ("LOWER_CIRCUIT_LIMIT", "FLOAT64", ""),
    ("OI", "INT64", ""), ("OI_DAY_HIGH", "INT64", ""), ("OI_DAY_LOW", "INT64", ""),
    *DEPTH_COLUMNS,
    *CHANGE_COLUMNS,
    ("LOAD_TIMESTAMP", "DATETIME", "When this row was loaded, IST"),
]


class LoginNeeded(RuntimeError):
    """The day's Kite login has not been done (or has expired)."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def now_ist():
    return datetime.now(IST).replace(tzinfo=None, microsecond=0)


def as_text(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def num(value, cast=float):
    try:
        return cast(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def kite_time(text):
    """Kite times look like '2026-12-09 09:30:01' (already IST) -> datetime."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text)[:19].replace("T", " "))
    except ValueError:
        return None


def last_complete_day(now=None):
    """Today if the market day is over (after 4 PM IST), else yesterday."""
    now = now or now_ist()
    return now.date() if now.hour >= 16 else now.date() - timedelta(days=1)


def last_trading_day(day, holidays=None):
    """`day` itself if it is a trading day, else the trading day before it."""
    holidays = load_holidays() if holidays is None else holidays
    while not is_trading_day(day, holidays):
        day -= timedelta(days=1)
    return day


def trading_days(start, end, holidays=None):
    holidays = load_holidays() if holidays is None else holidays
    out, day = [], start
    while day <= end:
        if is_trading_day(day, holidays):
            out.append(day)
        day += timedelta(days=1)
    return out


def date_chunks(start, end, size=MAX_DAYS_PER_CALL):
    while start <= end:
        stop = min(start + timedelta(days=size - 1), end)
        yield start, stop
        start = stop + timedelta(days=1)


def load_holidays(path=HOLIDAY_FILE):
    import csv
    with open(path, newline="") as f:
        return {date.fromisoformat(r["DATE"]) for r in csv.DictReader(f)}


def is_trading_day(day, holidays=None):
    """Weekday and not an NSE holiday. If the year isn't in the list yet,
    weekdays count as trading days (and a warning is printed)."""
    holidays = load_holidays() if holidays is None else holidays
    if day.weekday() >= 5:
        return False
    if not any(h.year == day.year for h in holidays):
        print(f"WARNING: no NSE holiday list for {day.year} yet; add it to nse_holidays.csv")
    return day not in holidays


def chunks(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# ---------------------------------------------------------------------------
# Kite
# ---------------------------------------------------------------------------

def read_secret(name):
    from google.cloud import secretmanager
    client = secretmanager.SecretManagerServiceClient()
    path = f"projects/{PROJECT_ID}/secrets/{name}/versions/latest"
    return client.access_secret_version(name=path).payload.data.decode().strip()


class Kite:
    def __init__(self, api_key, access_token, session=None):
        self.http = session or requests.Session()
        self.http.headers.update({"X-Kite-Version": "3",
                                  "Authorization": f"token {api_key}:{access_token}"})

    @classmethod
    def from_secrets(cls):
        try:
            return cls(read_secret(API_KEY_SECRET), read_secret(ACCESS_TOKEN_SECRET))
        except Exception as e:  # noqa: BLE001
            raise LoginNeeded(f"Kite key or today's login token not found ({type(e).__name__}). "
                              "Run login.py first.") from e

    def _get(self, path, params, pause):
        for attempt in range(5):
            time.sleep(pause)
            r = self.http.get(f"{KITE_API}{path}", params=params, timeout=30)
            if r.status_code == 403:
                raise LoginNeeded("Kite says the login token is not valid. Run login.py again.")
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()["data"]
        raise RuntimeError(f"Kite kept failing for {path}")

    def check(self):
        self._get("/user/profile", None, 0)

    def daily_candles(self, token, start, end):
        rows = []
        for a, b in date_chunks(start, end):
            data = self._get(f"/instruments/historical/{token}/day",
                             {"from": f"{a} 00:00:00", "to": f"{b} 23:59:59", "oi": 1},
                             HIST_PAUSE)
            rows += data.get("candles", [])
        return rows

    def quotes(self, kite_symbols):
        out = {}
        for part in chunks(kite_symbols, QUOTES_PER_CALL):
            out.update(self._get("/quote", [("i", f"NSE:{s}") for s in part], QUOTE_PAUSE))
        return out


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------

def bq():
    from google.cloud import bigquery
    return bigquery.Client(project=PROJECT_ID, location=LOCATION)


def schema(columns):
    from google.cloud import bigquery
    return [bigquery.SchemaField(n, t, description=d) for n, t, d in columns]


def ensure_tables(client):
    """Create the dataset and the 4 tables if missing. Never drops anything."""
    from google.cloud import bigquery
    ds = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    ds.location = LOCATION
    client.create_dataset(ds, exists_ok=True)
    for table, cols, desc, part, cluster in (
        (DAILY_TODAY, DAILY_COLUMNS, "Daily prices: latest trading day only.", None, None),
        (DAILY_MASTER, DAILY_COLUMNS, "Daily prices: every day, raw; last 10 days corrected to Kite's final values.",
         "TRADE_DATE", ["ISIN_NUMBER"]),
        (DAILY_ADJUSTED, DAILY_COLUMNS, "Daily prices adjusted for splits and bonuses, as Kite.",
         "TRADE_DATE", ["ISIN_NUMBER"]),
        (CA_LOG, CA_COLUMNS, "Splits and bonuses detected, one row per event.",
         None, None),
        (SNAP_TODAY, SNAP_COLUMNS, "Intraday snapshots: today's slots only.", None, None),
        (SNAP_MASTER, SNAP_COLUMNS, "Intraday snapshots: every slot, append only.",
         "TRADE_DATE", ["ISIN_NUMBER", "SNAPSHOT_SLOT"]),
    ):
        t = bigquery.Table(table, schema=schema(cols))
        t.description = desc
        if part:
            t.time_partitioning = bigquery.TimePartitioning(field=part)
            t.clustering_fields = cluster
        client.create_table(t, exists_ok=True)


def load(client, rows, table, columns, mode):
    from google.cloud import bigquery
    data = [{k: as_text(v) for k, v in r.items()} for r in rows]
    client.load_table_from_json(data, table, job_config=bigquery.LoadJobConfig(
        schema=schema(columns), write_disposition=mode)).result()


def query(client, sql, **params):
    from google.cloud import bigquery
    kinds = {str: "STRING", date: "DATE", int: "INT64"}
    qp = []
    for k, v in params.items():
        if isinstance(v, list):
            qp.append(bigquery.ArrayQueryParameter(k, "STRING", v))
        else:
            qp.append(bigquery.ScalarQueryParameter(k, kinds[type(v)], v))
    return list(client.query(sql, job_config=bigquery.QueryJobConfig(query_parameters=qp)).result())


def stage(client, rows, columns):
    """Load rows into a new staging table that deletes itself after a day, even
    if the run is killed before it can clean up."""
    from google.cloud import bigquery
    staging = f"{PROJECT_ID}.{DATASET_ID}._staging_{uuid.uuid4().hex[:12]}"
    t = bigquery.Table(staging, schema=schema(columns))
    t.expires = datetime.now(IST) + timedelta(hours=STAGING_EXPIRY_HOURS)
    client.create_table(t)
    load(client, rows, staging, columns, "WRITE_APPEND")
    return staging


def append_new_only(client, rows, master, columns, keys):
    """Add rows to a master, skipping keys already there.
    Rows go to a short-lived staging table first; the master is only INSERTed into."""
    if not rows:
        return 0
    staging = stage(client, rows, columns)
    try:
        cols = ", ".join(n for n, _, _ in columns)
        match = " AND ".join(f"M.{k} = S.{k}" for k in keys)
        job = client.query(
            f"INSERT INTO `{master}` ({cols}) "
            f"SELECT {cols} FROM `{staging}` S "
            f"WHERE NOT EXISTS (SELECT 1 FROM `{master}` M WHERE {match}) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {', '.join('S.' + k for k in keys)}) = 1")
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


def upsert_recent(client, rows, table, columns, keys, compare=COMPARE_FIELDS):
    """Add missing rows, and update stored rows whose prices or volume differ.
    Returns (rows added, rows corrected)."""
    if not rows:
        return 0, 0
    staging = stage(client, rows, columns)
    try:
        names = [n for n, _, _ in columns]
        match = " AND ".join(f"T.{k} = S.{k}" for k in keys)
        differs = " OR ".join(f"T.{c} IS DISTINCT FROM S.{c}" for c in compare)
        sets = ", ".join(f"{n} = S.{n}" for n in names if n not in keys)
        q = (f"SELECT {', '.join(names)} FROM `{staging}` "
             f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {', '.join(keys)}) = 1")
        before = {"I": 0, "U": 0}
        counts = query(client,
            f"SELECT COUNTIF(T.{keys[0]} IS NULL) AS I, "
            f"COUNTIF(T.{keys[0]} IS NOT NULL AND ({differs})) AS U "
            f"FROM ({q}) S LEFT JOIN `{table}` T ON {match}")
        if counts:
            before = counts[0]
        client.query(
            f"MERGE `{table}` T USING ({q}) S ON {match} "
            f"WHEN MATCHED AND ({differs}) THEN UPDATE SET {sets} "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join(names)}) VALUES ({', '.join('S.' + n for n in names)})"
        ).result()
        return before["I"] or 0, before["U"] or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


def load_stocks(client, symbols=None):
    """Stocks to fetch: the stock list rows with ON_KITE = yes."""
    sql = (f"SELECT ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY, KITE_TRADINGSYMBOL, DATE_OF_LISTING, "
           f"KITE_INSTRUMENT_TOKEN, {', '.join(n for n, _, _ in CHANGE_COLUMNS)} "
           f"FROM `{STOCK_TABLE}` WHERE ON_KITE AND KITE_INSTRUMENT_TOKEN IS NOT NULL")
    if symbols:
        return [dict(r.items()) for r in query(client, sql + " AND SYMBOL IN UNNEST(@s)", s=symbols)]
    return [dict(r.items()) for r in query(client, sql)]


def change_fields(stock):
    return {n: stock.get(n) for n, _, _ in CHANGE_COLUMNS}


# ---------------------------------------------------------------------------
# Daily prices
# ---------------------------------------------------------------------------

def candle_rows(stock, candles, load_ts):
    rows = []
    for c in candles:
        rows.append({
            "TRADE_DATE": kite_time(c[0]).date(),
            "ISIN_NUMBER": stock["ISIN_NUMBER"],
            "SYMBOL": stock["SYMBOL"],
            "NAME_OF_COMPANY": stock["NAME_OF_COMPANY"],
            "KITE_INSTRUMENT_TOKEN": stock["KITE_INSTRUMENT_TOKEN"],
            "OPEN": num(c[1]), "HIGH": num(c[2]), "LOW": num(c[3]), "CLOSE": num(c[4]),
            "VOLUME": num(c[5], int),
            "OI": num(c[6], int) if len(c) > 6 else None,
            **change_fields(stock),
            "LOAD_TIMESTAMP": load_ts,
        })
    return rows


def fetch_window(end_day, bookmark, backfill, days=NORMAL_WINDOW_DAYS):
    """Which days to ask Kite for, for one stock (days=0: only end_day)."""
    if backfill:
        start = bookmark + timedelta(days=1) if bookmark else BACKFILL_START
    else:
        start = end_day - timedelta(days=days)
    return (start, end_day) if start <= end_day else None


def bookmarks(client):
    """{isin: (first stored date, last stored date)} from the master."""
    return {r["ISIN_NUMBER"]: (r["FIRST_DATE"], r["LAST_DATE"]) for r in query(
        client, f"SELECT ISIN_NUMBER, MIN(TRADE_DATE) AS FIRST_DATE, MAX(TRADE_DATE) AS LAST_DATE "
                f"FROM `{DAILY_MASTER}` GROUP BY ISIN_NUMBER")}


def backfill_bookmark(stock, marks):
    """Where a backfill can resume for one stock.
    If its stored history already reaches back to 2020-01-01 (or to its listing
    date, if later), carry on from its last stored date. Otherwise (e.g. only
    recent days are stored) return None, so the whole history is fetched; days
    already stored are skipped when saving."""
    first_last = marks.get(stock["ISIN_NUMBER"])
    if not first_last:
        return None
    first, last = first_last
    listed = stock.get("DATE_OF_LISTING")
    history_start = max(BACKFILL_START, listed) if listed else BACKFILL_START
    return last if first <= history_start + timedelta(days=10) else None


def stored_closes(client, since, isins=None):
    """Closes already in the adjusted table from `since` on: {isin: {date: close}}."""
    sql = f"SELECT ISIN_NUMBER, TRADE_DATE, CLOSE FROM `{DAILY_ADJUSTED}` WHERE TRADE_DATE >= @d"
    rows = (query(client, sql + " AND ISIN_NUMBER IN UNNEST(@i)", d=since, i=isins) if isins
            else query(client, sql, d=since))
    out = {}
    for r in rows:
        out.setdefault(r["ISIN_NUMBER"], {})[r["TRADE_DATE"]] = r["CLOSE"]
    return out


def find_adjustment(new_rows, old_closes, tolerance=ADJUST_TOLERANCE, spread=SPLIT_RATIO_SPREAD):
    """Has Kite adjusted this stock's history for a split or bonus?
    Compares Kite's closes now with the adjusted table, day by day (oldest first).
    A split moves EVERY day before the ex-date by the same ratio, so it is a split
    only when the days that differ are the oldest ones in a row (no matching day
    in between), there are at least 2 of them, and their ratios agree.
    A single day that differs is a corrected (provisional) close, not a split.
    Returns (first date, old close, new close) or None."""
    pairs = []
    for r in sorted(new_rows, key=lambda x: x["TRADE_DATE"]):
        old, new = old_closes.get(r["TRADE_DATE"]), r["CLOSE"]
        if old and new:
            pairs.append((r["TRADE_DATE"], old, new))
    changed = []
    for day, old, new in pairs:
        if abs(old / new - 1) > tolerance:
            changed.append((day, old, new))
        else:
            break   # first matching day: everything after it is after the ex-date
    if len(changed) < 2:
        return None
    ratios = [old / new for _, old, new in changed]
    if max(ratios) / min(ratios) - 1 > spread:
        return None
    return changed[0]


def replace_stock_adjusted(client, isin, rows):
    """Swap one stock's rows in the adjusted table in a single transaction."""
    staging = f"{PROJECT_ID}.{DATASET_ID}._staging_{uuid.uuid4().hex[:12]}"
    load(client, rows, staging, DAILY_COLUMNS, "WRITE_TRUNCATE")
    try:
        cols = ", ".join(n for n, _, _ in DAILY_COLUMNS)
        query(client,
              f"BEGIN TRANSACTION; "
              f"DELETE FROM `{DAILY_ADJUSTED}` WHERE ISIN_NUMBER = @i; "
              f"INSERT INTO `{DAILY_ADJUSTED}` ({cols}) SELECT {cols} FROM `{staging}`; "
              f"COMMIT TRANSACTION;", i=isin)
    finally:
        client.delete_table(staging, not_found_ok=True)


def save_batch(client, rows, split_rows=()):
    """Normal stocks: new days added, changed days corrected (master and adjusted).
    Stocks with a split just found: new days added to the master only (it keeps
    raw prices); their adjusted rows are replaced by the full reload afterwards.
    Returns (rows added to the master, master rows corrected)."""
    keys = ["TRADE_DATE", "ISIN_NUMBER"]
    added, fixed = upsert_recent(client, rows, DAILY_MASTER, DAILY_COLUMNS, keys)
    upsert_recent(client, rows, DAILY_ADJUSTED, DAILY_COLUMNS, keys)
    added += append_new_only(client, list(split_rows), DAILY_MASTER, DAILY_COLUMNS, keys)
    return added, fixed


def reload_adjusted(client, kite, stock, change, end_day, load_ts):
    """A split/bonus was found: pull the stock's full history again into the adjusted table."""
    candles = kite.daily_candles(stock["KITE_INSTRUMENT_TOKEN"], BACKFILL_START, end_day)
    rows = candle_rows(stock, candles, load_ts)
    replace_stock_adjusted(client, stock["ISIN_NUMBER"], rows)
    day, old, new = change
    load(client, [{
        "DETECTED_DATE": load_ts.date(), "ISIN_NUMBER": stock["ISIN_NUMBER"],
        "SYMBOL": stock["SYMBOL"], "KITE_INSTRUMENT_TOKEN": stock["KITE_INSTRUMENT_TOKEN"],
        "COMPARE_DATE": day, "OLD_CLOSE": old, "NEW_CLOSE": new,
        "DETECTED_RATIO": round(old / new, 4), "ROWS_RELOADED": len(rows),
        "LOAD_TIMESTAMP": load_ts,
    }], CA_LOG, CA_COLUMNS, "WRITE_APPEND")
    print(f"  {stock['SYMBOL']}: split/bonus found (ratio {old / new:.4f}); "
          f"{len(rows)} days reloaded into the adjusted table")


def run_daily(end_day=None, symbols=None, backfill=False, kite=None, client=None,
              days=NORMAL_WINDOW_DAYS):
    today = now_ist().date()
    if end_day is None and not backfill and not is_trading_day(today):
        msg = f"Daily prices: {today} is not an NSE trading day. Nothing to do."
        print(msg)
        return msg
    end_day = end_day or last_complete_day()
    client = client or bq()
    kite = kite or Kite.from_secrets()
    kite.check()
    ensure_tables(client)
    stocks = load_stocks(client, symbols)
    marks = bookmarks(client) if backfill else {}
    print(f"Daily prices up to {end_day}: {len(stocks)} stocks, backfill={backfill}")
    old = {} if backfill else stored_closes(
        client, end_day - timedelta(days=days),
        [s["ISIN_NUMBER"] for s in stocks] if symbols else None)

    load_ts, rows, split_rows, failed, added, fixed, reloads = now_ist(), [], [], [], 0, 0, []
    for i, s in enumerate(stocks, 1):
        mark = backfill_bookmark(s, marks) if backfill else None
        window = fetch_window(end_day, mark, backfill, days)
        try:
            if window is not None:  # None = already up to date
                got = candle_rows(s, kite.daily_candles(s["KITE_INSTRUMENT_TOKEN"], *window), load_ts)
                change = None if backfill else find_adjustment(got, old.get(s["ISIN_NUMBER"], {}))
                if change:
                    reloads.append((s, change))
                    split_rows += got
                else:
                    rows += got
        except LoginNeeded:
            raise
        except Exception as e:  # noqa: BLE001 - one stock failing doesn't stop the rest
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: failed ({e})")
        if i % 100 == 0 or i == len(stocks):  # save as we go, so a stop loses little
            if backfill:
                added += append_new_only(client, rows, DAILY_MASTER, DAILY_COLUMNS,
                                         ["TRADE_DATE", "ISIN_NUMBER"])
                append_new_only(client, rows, DAILY_ADJUSTED, DAILY_COLUMNS,
                                ["TRADE_DATE", "ISIN_NUMBER"])
            else:
                a, f = save_batch(client, rows, split_rows)
                added, fixed = added + a, fixed + f
            print(f"  {i}/{len(stocks)} stocks done, {added} new rows, {fixed} corrected rows")
            rows, split_rows = [], []

    refresh_daily_today(client)   # before the reloads, so a slow run can't leave it stale

    deadline = time.monotonic() + RELOAD_BUDGET_MINUTES * 60
    done, postponed = 0, 0
    for s, change in reloads:
        if time.monotonic() > deadline:
            postponed += 1
            continue
        try:
            reload_adjusted(client, kite, s, change, end_day, load_ts)
            done += 1
        except LoginNeeded:
            raise
        except Exception as e:  # noqa: BLE001
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: adjusted reload failed ({e}); will retry next run")

    msg = (f"Daily prices: {added} new rows added to the master, {fixed} rows corrected. "
           f"Splits/bonuses found: {len(reloads)} ({done} reloaded, {postponed} left for "
           f"the next run). Failed stocks: {len(failed)}.")
    print(msg)
    return msg


def missing_days(counts, days, stock_count, coverage=CATCHUP_MIN_COVERAGE):
    """Trading days with fewer stocks than `coverage` of the stock list."""
    return [d for d in days if counts.get(d, 0) < stock_count * coverage]


def run_daily_catchup(kite=None, client=None, now=None):
    """Fill trading days missed in the last 30 days (e.g. no Kite login that day).
    Cheap when nothing is missing: one small query, no Kite call."""
    now = now or now_ist()
    end_day = last_trading_day(last_complete_day(now))
    days = trading_days(end_day - timedelta(days=CATCHUP_LOOKBACK_DAYS), end_day)
    client = client or bq()
    ensure_tables(client)
    stocks = load_stocks(client)
    counts = {r["TRADE_DATE"]: r["N"] for r in query(
        client, f"SELECT TRADE_DATE, COUNT(*) AS N FROM `{DAILY_MASTER}` "
                f"WHERE TRADE_DATE >= @d GROUP BY TRADE_DATE", d=days[0])}
    missing = missing_days(counts, days, len(stocks))
    if not missing:
        msg = f"Daily catch-up: nothing missing in the last {CATCHUP_LOOKBACK_DAYS} days."
        print(msg)
        return msg
    gaps = ", ".join(f"{d:%d %b}" for d in missing)
    try:
        kite = kite or Kite.from_secrets()
        kite.check()
    except LoginNeeded:
        msg = f"Daily catch-up: missing {gaps}, waiting for today's Kite login."
        print(msg)
        return msg
    window = max(NORMAL_WINDOW_DAYS, (end_day - missing[0]).days)
    print(f"Daily catch-up: missing {gaps}; re-running up to {end_day} with {window} days.")
    return f"Catch-up for {gaps}. " + run_daily(end_day, kite=kite, client=client, days=window)


def refresh_daily_today(client):
    """Today table = the master's latest trading day, rebuilt from the master."""
    cols = ", ".join(n for n, _, _ in DAILY_COLUMNS)
    client.query(
        f"CREATE OR REPLACE TABLE `{DAILY_TODAY}` AS SELECT {cols} FROM `{DAILY_MASTER}` "
        f"WHERE TRADE_DATE = (SELECT MAX(TRADE_DATE) FROM `{DAILY_MASTER}`)").result()


# ---------------------------------------------------------------------------
# Intraday snapshots
# ---------------------------------------------------------------------------

def depth_fields(depth):
    out = {}
    for side, key in (("BID", "buy"), ("ASK", "sell")):
        levels = (depth or {}).get(key) or []
        for i in range(5):
            lv = levels[i] if i < len(levels) else {}
            out[f"{side}_{i + 1}_PRICE"] = num(lv.get("price"))
            out[f"{side}_{i + 1}_QTY"] = num(lv.get("quantity"), int)
            out[f"{side}_{i + 1}_ORDERS"] = num(lv.get("orders"), int)
    return out


def snapshot_rows(stocks, quotes, trade_date, slot, snap_ts):
    rows = []
    for s in stocks:
        q = quotes.get(f"NSE:{s['KITE_TRADINGSYMBOL']}")
        if not q:
            continue
        ohlc = q.get("ohlc") or {}
        rows.append({
            "TRADE_DATE": trade_date, "SNAPSHOT_SLOT": slot, "SNAPSHOT_TIME": snap_ts,
            "ISIN_NUMBER": s["ISIN_NUMBER"], "SYMBOL": s["SYMBOL"],
            "NAME_OF_COMPANY": s["NAME_OF_COMPANY"],
            "KITE_INSTRUMENT_TOKEN": s["KITE_INSTRUMENT_TOKEN"],
            "KITE_TIMESTAMP": kite_time(q.get("timestamp")),
            "LAST_TRADE_TIME": kite_time(q.get("last_trade_time")),
            "LAST_PRICE": num(q.get("last_price")),
            "LAST_QUANTITY": num(q.get("last_quantity"), int),
            "DAY_OPEN": num(ohlc.get("open")), "DAY_HIGH": num(ohlc.get("high")),
            "DAY_LOW": num(ohlc.get("low")), "PREV_CLOSE": num(ohlc.get("close")),
            "NET_CHANGE": num(q.get("net_change")),
            "VOLUME": num(q.get("volume"), int),
            "AVERAGE_PRICE": num(q.get("average_price")),
            "BUY_QUANTITY": num(q.get("buy_quantity"), int),
            "SELL_QUANTITY": num(q.get("sell_quantity"), int),
            "UPPER_CIRCUIT_LIMIT": num(q.get("upper_circuit_limit")),
            "LOWER_CIRCUIT_LIMIT": num(q.get("lower_circuit_limit")),
            "OI": num(q.get("oi"), int), "OI_DAY_HIGH": num(q.get("oi_day_high"), int),
            "OI_DAY_LOW": num(q.get("oi_day_low"), int),
            **depth_fields(q.get("depth")),
            **change_fields(s),
            "LOAD_TIMESTAMP": snap_ts,
        })
    return rows


def snapshot_slot(now, requested=None):
    """The slot a snapshot taken at `now` belongs to (None = before the open).
    The requested slot is used only if the run is within SLOT_GRACE_MINUTES after it."""
    t = now.hour * 60 + now.minute
    if t < MARKET_OPEN[0] * 60 + MARKET_OPEN[1]:
        return None
    if t >= MARKET_CLOSE[0] * 60 + MARKET_CLOSE[1]:
        return CLOSE_SLOT
    candidates = [requested] if requested else list(SLOTS)
    for slot in candidates:
        h, m = map(int, slot.split(":"))
        if 0 <= t - (h * 60 + m) <= SLOT_GRACE_MINUTES:
            return slot
    return f"{now:%H:%M}"


def run_snapshot(slot=None, symbols=None, kite=None, client=None, now=None):
    if slot and slot not in SLOTS:
        raise ValueError(f"Slot must be one of {SLOTS}")
    snap_ts = now or now_ist()
    trade_date = snap_ts.date()
    if not is_trading_day(trade_date):
        msg = f"Snapshot: {trade_date} is not an NSE trading day. Nothing saved."
        print(msg)
        return msg
    asked, slot = slot, snapshot_slot(snap_ts, slot)
    if slot is None:
        msg = "Snapshot: the market has not opened yet. Nothing saved."
        print(msg)
        return msg
    if asked and slot != asked:
        print(f"Snapshot: asked for {asked} but it is {snap_ts:%H:%M}; saving as {slot}.")
    client = client or bq()
    kite = kite or Kite.from_secrets()
    kite.check()
    ensure_tables(client)
    stocks = load_stocks(client, symbols)

    quotes = kite.quotes([s["KITE_TRADINGSYMBOL"] for s in stocks])
    rows = snapshot_rows(stocks, quotes, trade_date, slot, snap_ts)
    traded = sum(1 for r in rows if r["LAST_TRADE_TIME"] and r["LAST_TRADE_TIME"].date() == trade_date)
    if rows and traded < len(rows) / 2:
        msg = (f"Snapshot {slot}: only {traded} of {len(rows)} stocks traded today; "
               f"the market looks closed. Nothing saved.")
        print(msg)
        return msg

    # Today table: clear other days and this slot, then add this slot
    query(client, f"DELETE FROM `{SNAP_TODAY}` WHERE TRADE_DATE != @d OR SNAPSHOT_SLOT = @slot",
          d=trade_date, slot=slot)
    if rows:
        load(client, rows, SNAP_TODAY, SNAP_COLUMNS, "WRITE_APPEND")
    if slot == CLOSE_SLOT:   # closing quotes: a re-run replaces them
        query(client, f"DELETE FROM `{SNAP_MASTER}` WHERE TRADE_DATE = @d AND SNAPSHOT_SLOT = @slot",
              d=trade_date, slot=slot)
    added = append_new_only(client, rows, SNAP_MASTER, SNAP_COLUMNS,
                            ["TRADE_DATE", "SNAPSHOT_SLOT", "ISIN_NUMBER"])
    msg = (f"Snapshot {slot} on {trade_date}: {len(rows)} of {len(stocks)} stocks quoted, "
           f"{added} new rows in the master.")
    print(msg)
    return msg


# ---------------------------------------------------------------------------
# Entry points: web (for Cloud Scheduler) and command line (for tests)
# ---------------------------------------------------------------------------

def make_app():
    from flask import Flask, request
    app = Flask(__name__)

    def symbols_arg():
        s = request.args.get("symbols")
        return [x.strip().upper() for x in s.split(",")] if s else None

    @app.route("/daily", methods=["GET", "POST"])
    def daily():
        try:
            d = request.args.get("date")
            days = int(request.args.get("days", NORMAL_WINDOW_DAYS))
            return run_daily(date.fromisoformat(d) if d else None, symbols_arg(),
                             request.args.get("backfill") == "yes", days=days), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"Daily prices failed: {e}", 500

    @app.route("/catchup", methods=["GET", "POST"])
    def catchup():
        try:
            return run_daily_catchup(), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"Daily catch-up failed: {e}", 500

    @app.route("/snapshot", methods=["GET", "POST"])
    def snapshot():
        try:
            return run_snapshot(request.args.get("slot") or None, symbols_arg()), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"Snapshot failed: {e}", 500

    return app


def main(argv=None):
    p = argparse.ArgumentParser(description="Kite market data")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("daily", help="daily prices")
    d.add_argument("--date", help="last day to fetch, e.g. 2026-12-08 (default: last complete day)")
    d.add_argument("--symbols", help="test with a few stocks, e.g. TCS,RELIANCE,INFY")
    d.add_argument("--backfill", action="store_true", help="fill history from 2020-01-01")
    d.add_argument("--days", type=int, default=NORMAL_WINDOW_DAYS,
                   help="how many days back to re-check (0 = only the last day)")
    sub.add_parser("catchup", help="fill trading days missed in the last 30 days")
    s = sub.add_parser("snapshot", help="intraday snapshot")
    s.add_argument("--slot", choices=SLOTS, help="default: decided by the clock")
    s.add_argument("--symbols")
    a = p.parse_args(argv)
    syms = [x.strip().upper() for x in a.symbols.split(",")] if a.symbols else None
    if a.cmd == "daily":
        run_daily(date.fromisoformat(a.date) if a.date else None, syms, a.backfill, days=a.days)
    elif a.cmd == "catchup":
        run_daily_catchup()
    else:
        run_snapshot(a.slot, syms)


app = make_app()

if __name__ == "__main__":
    main()
