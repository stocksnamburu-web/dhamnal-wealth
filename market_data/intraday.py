"""
Kite 1-minute candles: pulled every 30 minutes, moved to the master the next morning.

A separate web service from the daily prices / snapshots service, so a pull that
takes 15 to 20 minutes never holds up a snapshot. It reuses main.py's helpers
and only READS the stock list (rows with ON_KITE = yes).

Dataset dw_kite_market_data, all dates and times IST. Prices are raw (not
adjusted for splits or bonuses). Every candle is Kite's official candle from
the historical API.

TABLES
  stocks_intraday_1min_today   the day's candles. Each pull (09:45, 10:15 ...
                               15:15, and a last one at 15:45 after the close)
                               replaces each stock's rows for today with Kite's
                               candles from 09:15 up to the last finished minute.
                               The day stays here overnight.
  stocks_intraday_1min_master  append only, filled ONLY by the next-morning move
                               (and the one-off backfill, which refuses to run in
                               market hours). Today's data is never written here.
                               Key: TRADE_DATE + CANDLE_TIME + ISIN_NUMBER, no
                               duplicates. Partitioned by day; days older than
                               1 year are dropped automatically.

VIEWS (today plus history together, so a dashboard needs no joins)
  stocks_intraday_1min_all, stocks_intraday_2min, stocks_intraday_5min

NEXT-MORNING MOVE (09:00 IST, weekdays, no Kite login needed)
  1. Checks every PAST day held in the today table: candle times inside 09:15
     to 15:29, no empty / zero / negative prices, HIGH >= LOW, volume not
     negative, and at least half the stock list has candles.
  2. Only if the checks pass: in ONE transaction, that day is added to the
     master (duplicates skipped) and removed from the today table. If a check
     fails, the day stays in the today table (still visible in the views) and
     the job reports the failure; running it again is safe.
  Friday's data moves on Monday morning; a day before a holiday moves on the
  next weekday morning.

BACKFILL (one-off, Cloud Run job): python intraday.py backfill --days 365
  First checks that Kite serves minute data that far back, then fills the master
  in 60-day chunks per stock (Kite's limit). Safe to run again: stocks already
  filled are skipped, and rows already stored are never added twice.

CATCH-UP AFTER MISSED LOGINS (/catchup, scheduled every evening, weekends too)
  Looks at the last 30 days of the master for trading days with fewer than
  95% of the stock list (days still in the today table are left to the
  morning move). If none, it stops at once (no Kite call). Otherwise, with a
  valid Kite login, it fetches only the missing stock-days, one call per
  stock, and adds them (no duplicates). It refuses to run in market hours,
  so it never slows the live pulls. With no valid login it just says so; the
  next evening's run tries again. Safe to repeat.

Test mode: python intraday.py pull --symbols TCS,RELIANCE,INFY
"""

import argparse
import os
import sys
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main as md  # noqa: E402  (shared helpers: Kite, BigQuery, holidays, stock list)

PROJECT_ID, DATASET_ID = md.PROJECT_ID, md.DATASET_ID
MIN_TODAY = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_1min_today"
MIN_MASTER = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_1min_master"
VIEW_ALL = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_1min_all"
VIEW_2MIN = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_2min"
VIEW_5MIN = f"{PROJECT_ID}.{DATASET_ID}.stocks_intraday_5min"

FIRST_CANDLE = dtime(9, 15)
LAST_CANDLE = dtime(15, 29)
RETENTION_DAYS = 365             # master keeps a rolling 1 year
MAX_MINUTE_DAYS = 60             # Kite: at most 60 days of minute candles per call
SAVE_EVERY_ROWS = 250_000        # save in parts, so memory stays small
MIN_COVERAGE = 0.5               # at least half the stock list must have candles
CHECK_SYMBOL = os.environ.get("CHECK_SYMBOL", "RELIANCE")

KEYS = ["TRADE_DATE", "CANDLE_TIME", "ISIN_NUMBER"]
MIN_COLUMNS = [
    ("TRADE_DATE", "DATE", "Trading day, IST"),
    ("CANDLE_TIME", "DATETIME", "Start of the minute, IST (09:15 to 15:29)"),
    ("ISIN_NUMBER", "STRING", "The stock"),
    ("SYMBOL", "STRING", "NSE symbol when loaded"),
    ("KITE_INSTRUMENT_TOKEN", "INT64", "Kite token used"),
    ("OPEN", "FLOAT64", "Raw price, not adjusted"), ("HIGH", "FLOAT64", "Raw price, not adjusted"),
    ("LOW", "FLOAT64", "Raw price, not adjusted"), ("CLOSE", "FLOAT64", "Raw price, not adjusted"),
    ("VOLUME", "INT64", "Shares traded in the minute"),
    ("CANDLE_SOURCE", "STRING", "KITE_OFFICIAL (Kite historical API)"),
    ("LOAD_TIMESTAMP", "DATETIME", "When this row was loaded, IST"),
]
COLS = ", ".join(n for n, _, _ in MIN_COLUMNS)


class PacedKite(md.Kite):
    """Same as main.Kite, but waits only for what is left of the pause since the
    previous call (instead of a full pause on top of Kite's response time), so a
    sweep of every stock stays just under 3 calls a second."""

    _last = 0.0

    def _get(self, path, params, pause):
        wait = self._last + pause - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        return super()._get(path, params, 0)

    def minute_candles(self, token, start, end):
        """Kite's 1-minute candles from start to end (datetimes), 60 days per call."""
        rows, day = [], start.date()
        while day <= end.date():
            stop = min(day + timedelta(days=MAX_MINUTE_DAYS - 1), end.date())
            a = max(start, datetime.combine(day, dtime(0, 0)))
            b = min(end, datetime.combine(stop, dtime(23, 59, 59)))
            data = self._get(f"/instruments/historical/{token}/minute",
                             {"from": a.strftime("%Y-%m-%d %H:%M:%S"),
                              "to": b.strftime("%Y-%m-%d %H:%M:%S")}, md.HIST_PAUSE)
            rows += data.get("candles", [])
            day = stop + timedelta(days=1)
        return rows


# ---------------------------------------------------------------------------
# Rows and tables
# ---------------------------------------------------------------------------

def minute_rows(stock, candles, load_ts, before=None):
    """Kite candles -> rows. Keeps only market-hours minutes, and (for a live
    pull) only minutes that have finished (start < `before`)."""
    rows = []
    for c in candles:
        t = md.kite_time(c[0])
        if t is None or not FIRST_CANDLE <= t.time() <= LAST_CANDLE:
            continue
        if before is not None and t >= before:
            continue
        rows.append({
            "TRADE_DATE": t.date(), "CANDLE_TIME": t,
            "ISIN_NUMBER": stock["ISIN_NUMBER"], "SYMBOL": stock["SYMBOL"],
            "KITE_INSTRUMENT_TOKEN": stock["KITE_INSTRUMENT_TOKEN"],
            "OPEN": md.num(c[1]), "HIGH": md.num(c[2]), "LOW": md.num(c[3]),
            "CLOSE": md.num(c[4]), "VOLUME": md.num(c[5], int),
            "CANDLE_SOURCE": "KITE_OFFICIAL", "LOAD_TIMESTAMP": load_ts,
        })
    return rows


def bucket_view_sql(view, minutes):
    """N-minute candles built from the 1-minute data, buckets counted from 09:15."""
    start = "DATETIME(TRADE_DATE, TIME '09:15:00')"
    bucket = (f"DATETIME_ADD({start}, INTERVAL DIV(DATETIME_DIFF(CANDLE_TIME, {start}, MINUTE), "
              f"{minutes}) * {minutes} MINUTE)")
    return f"""
CREATE OR REPLACE VIEW `{view}`
OPTIONS (description = "{minutes}-minute candles built from the 1-minute candles (today plus history).")
AS
SELECT
  TRADE_DATE, {bucket} AS CANDLE_TIME, ISIN_NUMBER,
  ANY_VALUE(SYMBOL) AS SYMBOL, ANY_VALUE(KITE_INSTRUMENT_TOKEN) AS KITE_INSTRUMENT_TOKEN,
  ARRAY_AGG(OPEN ORDER BY CANDLE_TIME LIMIT 1)[OFFSET(0)] AS OPEN,
  MAX(HIGH) AS HIGH, MIN(LOW) AS LOW,
  ARRAY_AGG(CLOSE ORDER BY CANDLE_TIME DESC LIMIT 1)[OFFSET(0)] AS CLOSE,
  SUM(VOLUME) AS VOLUME, COUNT(*) AS MINUTES_WITH_TRADES
FROM `{VIEW_ALL}`
GROUP BY TRADE_DATE, CANDLE_TIME, ISIN_NUMBER
"""


def ensure_tables(client):
    """Create the 2 tables and 3 views if missing. Never drops anything."""
    from google.cloud import bigquery
    ds = bigquery.Dataset(f"{PROJECT_ID}.{DATASET_ID}")
    ds.location = md.LOCATION
    client.create_dataset(ds, exists_ok=True)
    today = bigquery.Table(MIN_TODAY, schema=md.schema(MIN_COLUMNS))
    today.description = "1-minute candles: today so far, refreshed every 30 minutes."
    client.create_table(today, exists_ok=True)
    master = bigquery.Table(MIN_MASTER, schema=md.schema(MIN_COLUMNS))
    master.description = "1-minute candles: every past day, append only, moved here the next morning. Rolling 1 year."
    master.time_partitioning = bigquery.TimePartitioning(
        field="TRADE_DATE", expiration_ms=RETENTION_DAYS * 86_400_000)
    master.clustering_fields = ["ISIN_NUMBER", "SYMBOL"]
    client.create_table(master, exists_ok=True)
    client.query(f"""
CREATE OR REPLACE VIEW `{VIEW_ALL}`
OPTIONS (description = "1-minute candles: history (master) plus today so far, in one place.")
AS
SELECT {COLS} FROM `{MIN_MASTER}`
UNION ALL
SELECT {COLS} FROM `{MIN_TODAY}`
""").result()
    client.query(bucket_view_sql(VIEW_2MIN, 2)).result()
    client.query(bucket_view_sql(VIEW_5MIN, 5)).result()


def staged(client, rows):
    staging = f"{PROJECT_ID}.{DATASET_ID}._staging_{uuid.uuid4().hex[:12]}"
    md.load(client, rows, staging, MIN_COLUMNS, "WRITE_TRUNCATE")
    return staging


def replace_today(client, rows, trade_date):
    """Swap these stocks' rows for `trade_date` in the today table (one transaction).
    Other days in the today table are left alone (only the end-of-day step moves them)."""
    if not rows:
        return
    staging = staged(client, rows)
    try:
        md.query(client,
                 f"BEGIN TRANSACTION; "
                 f"DELETE FROM `{MIN_TODAY}` WHERE TRADE_DATE = @d "
                 f"AND ISIN_NUMBER IN (SELECT DISTINCT ISIN_NUMBER FROM `{staging}`); "
                 f"INSERT INTO `{MIN_TODAY}` ({COLS}) SELECT {COLS} FROM `{staging}`; "
                 f"COMMIT TRANSACTION;", d=trade_date)
    finally:
        client.delete_table(staging, not_found_ok=True)


def append_master(client, rows, since):
    """Backfill: add rows to the master, skipping keys already there.
    `since` limits the duplicate check to the days being filled (cheaper)."""
    if not rows:
        return 0
    staging = staged(client, rows)
    try:
        job = client.query(
            f"INSERT INTO `{MIN_MASTER}` ({COLS}) "
            f"SELECT {COLS} FROM `{staging}` S "
            f"WHERE NOT EXISTS (SELECT 1 FROM `{MIN_MASTER}` M WHERE M.TRADE_DATE >= '{since}' "
            f"AND M.TRADE_DATE = S.TRADE_DATE AND M.CANDLE_TIME = S.CANDLE_TIME "
            f"AND M.ISIN_NUMBER = S.ISIN_NUMBER) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY S.TRADE_DATE, S.CANDLE_TIME, S.ISIN_NUMBER "
            f"ORDER BY S.LOAD_TIMESTAMP DESC) = 1")
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


# ---------------------------------------------------------------------------
# 30-minute pull
# ---------------------------------------------------------------------------

def sweep_today(client, kite, stocks, now):
    """Pull today's candles for every stock into the today table, in parts."""
    today, before = now.date(), now.replace(second=0)
    start = datetime.combine(today, FIRST_CANDLE)
    end = min(now, datetime.combine(today, LAST_CANDLE).replace(second=59))
    rows, failed, saved, have = [], [], 0, 0
    for i, s in enumerate(stocks, 1):
        try:
            got = minute_rows(s, kite.minute_candles(s["KITE_INSTRUMENT_TOKEN"], start, end),
                              now, before)
            rows += got
            have += 1 if got else 0
        except md.LoginNeeded:
            raise
        except Exception as e:  # noqa: BLE001 - one stock failing doesn't stop the rest
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: failed ({e})")
        if len(rows) >= SAVE_EVERY_ROWS or i == len(stocks):
            replace_today(client, rows, today)
            saved += len(rows)
            print(f"  {i}/{len(stocks)} stocks done, {saved} candles saved")
            rows = []
    return saved, have, failed


def run_pull(symbols=None, kite=None, client=None, now=None):
    now = now or md.now_ist()
    if not md.is_trading_day(now.date()):
        msg = f"1-minute pull: {now.date()} is not an NSE trading day. Nothing to do."
        print(msg)
        return msg
    if now.time() < dtime(9, 16):
        msg = "1-minute pull: the market has not opened yet. Nothing to do."
        print(msg)
        return msg
    client = client or md.bq()
    kite = kite or PacedKite.from_secrets()
    kite.check()
    ensure_tables(client)
    stocks = md.load_stocks(client, symbols)
    t0 = time.monotonic()
    saved, have, failed = sweep_today(client, kite, stocks, now)
    msg = (f"1-minute pull at {now:%H:%M}: {saved} candles for {have} of {len(stocks)} stocks "
           f"in {int(time.monotonic() - t0)}s. Failed stocks: {len(failed)}.")
    print(msg)
    return msg


# ---------------------------------------------------------------------------
# End of day: check, then move to the master
# ---------------------------------------------------------------------------

def check_day(client, day, stock_count):
    """Problems found in the today table for `day` (empty list = all good)."""
    r = md.query(client, f"""
SELECT COUNT(*) AS N, COUNT(DISTINCT ISIN_NUMBER) AS STOCKS,
  COUNTIF(DATE(CANDLE_TIME) != TRADE_DATE OR TIME(CANDLE_TIME) < '09:15:00'
          OR TIME(CANDLE_TIME) > '15:29:00') AS BAD_TIME,
  COUNTIF(OPEN IS NULL OR HIGH IS NULL OR LOW IS NULL OR CLOSE IS NULL
          OR OPEN <= 0 OR HIGH <= 0 OR LOW <= 0 OR CLOSE <= 0 OR HIGH < LOW) AS BAD_PRICE,
  COUNTIF(VOLUME IS NULL OR VOLUME < 0) AS BAD_VOLUME
FROM `{MIN_TODAY}` WHERE TRADE_DATE = @d""", d=day)[0]
    problems = []
    if r["BAD_TIME"]:
        problems.append(f"{r['BAD_TIME']} candles outside 09:15 to 15:29")
    if r["BAD_PRICE"]:
        problems.append(f"{r['BAD_PRICE']} candles with empty, zero or negative prices, or high below low")
    if r["BAD_VOLUME"]:
        problems.append(f"{r['BAD_VOLUME']} candles with empty or negative volume")
    if stock_count and r["STOCKS"] < stock_count * MIN_COVERAGE:
        problems.append(f"only {r['STOCKS']} of {stock_count} stocks have candles")
    return problems, r["N"], r["STOCKS"]


def move_day(client, day):
    """Add the day to the master (no duplicates) and clear it from the today table,
    in one transaction: the day is never in both, or in neither."""
    md.query(client,
             f"BEGIN TRANSACTION; "
             f"INSERT INTO `{MIN_MASTER}` ({COLS}) "
             f"SELECT {COLS} FROM `{MIN_TODAY}` S WHERE S.TRADE_DATE = @d "
             f"AND NOT EXISTS (SELECT 1 FROM `{MIN_MASTER}` M WHERE M.TRADE_DATE = @d "
             f"AND M.CANDLE_TIME = S.CANDLE_TIME AND M.ISIN_NUMBER = S.ISIN_NUMBER) "
             f"QUALIFY ROW_NUMBER() OVER (PARTITION BY S.CANDLE_TIME, S.ISIN_NUMBER "
             f"ORDER BY S.LOAD_TIMESTAMP DESC) = 1; "
             f"DELETE FROM `{MIN_TODAY}` WHERE TRADE_DATE = @d; "
             f"COMMIT TRANSACTION;", d=day)


def run_move(symbols=None, client=None, now=None):
    """Next-morning move (09:00 IST). Every PAST day in the today table is checked
    and, only if it passes, appended to the master and cleared from the today
    table. Today's own data is never moved. Needs no Kite login. Returns (message, ok)."""
    now = now or md.now_ist()
    client = client or md.bq()
    ensure_tables(client)
    stocks = md.load_stocks(client, symbols)
    days = [r["TRADE_DATE"] for r in md.query(
        client, f"SELECT DISTINCT TRADE_DATE FROM `{MIN_TODAY}` WHERE TRADE_DATE < @d "
                f"ORDER BY TRADE_DATE", d=now.date())]
    lines, ok = [], True
    for day in days:
        problems, n, have = check_day(client, day, len(stocks))
        if problems:
            ok = False
            lines.append(f"{day}: NOT moved, checks failed: {'; '.join(problems)}. "
                         f"It stays in the today table.")
            continue
        move_day(client, day)
        lines.append(f"{day}: {n} candles for {have} stocks checked and moved to the master.")
    if not days:
        lines.append("No past day in the today table to move.")
    msg = "1-minute move to master. " + " ".join(lines)
    print(msg)
    return msg, ok


# ---------------------------------------------------------------------------
# One-off backfill
# ---------------------------------------------------------------------------

def in_market_hours(now):
    return md.is_trading_day(now.date()) and dtime(9, 0) <= now.time() < dtime(16, 30)


def history_reaches(kite, stocks, start):
    """Test call: does Kite give minute candles as far back as `start`?"""
    probe = next((s for s in stocks if s["SYMBOL"] == CHECK_SYMBOL), stocks[0])
    end = datetime.combine(start + timedelta(days=10), dtime(23, 59))
    got = kite.minute_candles(probe["KITE_INSTRUMENT_TOKEN"], datetime.combine(start, dtime(0, 0)), end)
    first = md.kite_time(got[0][0]) if got else None
    print(f"History check with {probe['SYMBOL']}: first minute candle from {start} on = {first}")
    return bool(got)


def stored_ranges(client, since):
    return {r["ISIN_NUMBER"]: (r["FIRST_DATE"], r["LAST_DATE"]) for r in md.query(
        client, f"SELECT ISIN_NUMBER, MIN(TRADE_DATE) AS FIRST_DATE, MAX(TRADE_DATE) AS LAST_DATE "
                f"FROM `{MIN_MASTER}` WHERE TRADE_DATE >= @d GROUP BY ISIN_NUMBER", d=since)}


def run_catchup(kite=None, client=None, now=None):
    """Fill the stock-days missed in the last 30 days (e.g. no Kite login)."""
    now = now or md.now_ist()
    if in_market_hours(now):
        msg = "1-minute catch-up: not during market hours (09:00 to 16:30). Nothing to do."
        print(msg)
        return msg
    client = client or md.bq()
    ensure_tables(client)
    end = now.date() - timedelta(days=1)
    waiting = md.query(client, f"SELECT MIN(TRADE_DATE) AS D FROM `{MIN_TODAY}`")
    if waiting and waiting[0]["D"]:   # days still in the today table are moved by the morning job
        end = min(end, waiting[0]["D"] - timedelta(days=1))
    days = md.trading_days(now.date() - timedelta(days=md.CATCHUP_LOOKBACK_DAYS), end)
    if not days:
        return "1-minute catch-up: no past trading days to check."
    stocks = md.load_stocks(client)
    have = {}
    for r in md.query(client, f"SELECT DISTINCT TRADE_DATE, ISIN_NUMBER FROM `{MIN_MASTER}` "
                              f"WHERE TRADE_DATE BETWEEN @a AND @b", a=days[0], b=days[-1]):
        have.setdefault(r["TRADE_DATE"], set()).add(r["ISIN_NUMBER"])
    gap_days = md.missing_days({d: len(v) for d, v in have.items()}, days, len(stocks))
    if not gap_days:
        msg = f"1-minute catch-up: nothing missing in the last {md.CATCHUP_LOOKBACK_DAYS} days."
        print(msg)
        return msg
    gaps = ", ".join(f"{d:%d %b}" for d in gap_days)
    try:
        kite = kite or PacedKite.from_secrets()
        kite.check()
    except md.LoginNeeded:
        msg = f"1-minute catch-up: missing {gaps}, waiting for today's Kite login."
        print(msg)
        return msg
    print(f"1-minute catch-up: missing {gaps} for {len(stocks)} stocks")
    load_ts, rows, failed, added, fetched = now, [], [], 0, 0
    for i, s in enumerate(stocks, 1):
        listed = s.get("DATE_OF_LISTING")
        need = {d for d in gap_days if s["ISIN_NUMBER"] not in have.get(d, set())
                and not (listed and d < listed)}
        try:
            if need:
                got = minute_rows(s, kite.minute_candles(
                    s["KITE_INSTRUMENT_TOKEN"], datetime.combine(min(need), dtime(0, 0)),
                    datetime.combine(max(need), dtime(23, 59, 59))), load_ts)
                rows += [r for r in got if r["TRADE_DATE"] in need]
                fetched += 1
        except md.LoginNeeded:
            raise
        except Exception as e:  # noqa: BLE001
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: failed ({e})")
        if len(rows) >= SAVE_EVERY_ROWS or (i == len(stocks) and rows):
            added += append_master(client, rows, gap_days[0])
            print(f"  {i}/{len(stocks)} stocks checked, {added} candles added")
            rows = []
    msg = (f"1-minute catch-up for {gaps}: {fetched} stocks fetched, {added} candles added. "
           f"Failed stocks: {len(failed)}.")
    print(msg)
    return msg


def run_backfill(days, symbols=None, kite=None, client=None, now=None):
    now = now or md.now_ist()
    if in_market_hours(now):
        msg = "Backfill: refusing to run during market hours (09:00 to 16:30 on trading days)."
        print(msg)
        return msg
    days = min(days, RETENTION_DAYS)
    end_day = now.date() - timedelta(days=1)
    start_day = now.date() - timedelta(days=days)
    client = client or md.bq()
    kite = kite or PacedKite.from_secrets()
    kite.check()
    ensure_tables(client)
    stocks = md.load_stocks(client, symbols)
    if not history_reaches(kite, stocks, start_day):
        msg = f"Backfill stopped: Kite gave no minute candles around {start_day}. Nothing saved."
        print(msg)
        return msg
    waiting = md.query(client, f"SELECT MIN(TRADE_DATE) AS D FROM `{MIN_TODAY}`")
    if waiting and waiting[0]["D"]:   # days still in the today table are moved by the morning job
        end_day = min(end_day, waiting[0]["D"] - timedelta(days=1))
    ranges = stored_ranges(client, start_day)
    print(f"Backfill {start_day} to {end_day}: {len(stocks)} stocks")
    load_ts, rows, failed, added = now, [], [], 0
    for i, s in enumerate(stocks, 1):
        first_last = ranges.get(s["ISIN_NUMBER"])
        begin = start_day
        if first_last and first_last[0] <= start_day + timedelta(days=7):
            begin = first_last[1] + timedelta(days=1)   # already filled up to its last day
        try:
            if begin <= end_day:
                rows += minute_rows(s, kite.minute_candles(
                    s["KITE_INSTRUMENT_TOKEN"], datetime.combine(begin, dtime(0, 0)),
                    datetime.combine(end_day, dtime(23, 59, 59))), load_ts)
        except md.LoginNeeded:
            raise
        except Exception as e:  # noqa: BLE001
            failed.append(s["SYMBOL"])
            print(f"  {s['SYMBOL']}: failed ({e})")
        if len(rows) >= SAVE_EVERY_ROWS or i == len(stocks):
            added += append_master(client, rows, start_day)
            print(f"  {i}/{len(stocks)} stocks done, {added} candles added to the master")
            rows = []
    msg = f"Backfill done: {added} candles added. Failed stocks: {len(failed)}."
    print(msg)
    return msg


# ---------------------------------------------------------------------------
# Entry points: web (for Cloud Scheduler) and command line
# ---------------------------------------------------------------------------

def make_app():
    from flask import Flask, request
    app = Flask(__name__)

    def symbols_arg():
        s = request.args.get("symbols")
        return [x.strip().upper() for x in s.split(",")] if s else None

    @app.route("/pull", methods=["GET", "POST"])
    def pull():
        try:
            return run_pull(symbols_arg()), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"1-minute pull failed: {e}", 500

    @app.route("/catchup", methods=["GET", "POST"])
    def catchup():
        try:
            return run_catchup(), 200
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"1-minute catch-up failed: {e}", 500

    @app.route("/move", methods=["GET", "POST"])
    def move():
        try:
            msg, ok = run_move(symbols_arg())
            return msg, 200 if ok else 500
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}")
            return f"1-minute move to master failed: {e}", 500

    return app


def main(argv=None):
    p = argparse.ArgumentParser(description="Kite 1-minute candles")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, helptext in (("pull", "pull today's candles into the today table"),
                           ("move", "next morning: check past days and move them to the master"),
                           ("catchup", "fill stock-days missed in the last 30 days")):
        sub.add_parser(name, help=helptext).add_argument("--symbols")
    b = sub.add_parser("backfill", help="fill the master for past days")
    b.add_argument("--days", type=int, default=RETENTION_DAYS, help="how many calendar days back (max 365)")
    b.add_argument("--symbols")
    a = p.parse_args(argv)
    syms = [x.strip().upper() for x in a.symbols.split(",")] if a.symbols else None
    if a.cmd == "pull":
        run_pull(syms)
    elif a.cmd == "catchup":
        run_catchup()
    elif a.cmd == "move":
        _, ok = run_move(syms)
        sys.exit(0 if ok else 1)
    else:
        run_backfill(a.days, syms)


app = make_app()

if __name__ == "__main__":
    main()
