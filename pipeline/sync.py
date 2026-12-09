"""The daily job. One command does everything, and the very first run is the
same command as every later run:

  1. Close any earlier run that crashed (marked 'abandoned').
  2. NSE list ("nse"): copy new days of NSE's equity list from your download log.
     Kite list: save Kite's instruments. Then rebuild the stock master (one row per
     ISIN, your change rules, Kite match) and the change log.
  3. Stock list: save which stocks we track (e.g. Nifty 500) and who joined/left,
     plus which indices we track (Nifty 50, sector indices, ...).
  4. Daily candles for stocks ("candles" step) and indices ("indices" step),
     in batches of BATCH_SIZE:
       - no data yet          -> full history (HISTORY_YEARS)            action = initial
       - have data            -> from watermark minus OVERLAP_DAYS        action = incremental
       - overlap days differ  -> Kite re-adjusted (split/bonus): reload   action = refresh
     Each finished batch is a checkpoint: if the job stops, the next run
     continues from each stock's watermark. Failed stocks are retried next run.
  5. Quote snapshot after the close: circuit limits, VWAP, buy/sell quantity ("quotes").
  6. Your portfolio: holdings, positions, today's orders and trades ("portfolio", off by default).
  7. Coverage ("coverage"): NSE vs Kite vs price data, OK / WARNING / ERROR.
  8. Record how the run ended.
Choose the steps with STEPS in .env, or `./kite daily --only candles` for one run.
"""
import logging
import time as clock
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from .kite_fetch import KiteLoginNeeded
from .portfolio import portfolio_frames, quote_frame
from .universe import load_indices, load_universe

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
DAY_CANDLE_FINAL_AFTER = time(16, 0)  # before 4 PM IST today's candle is still moving


def last_complete_day(now_ist: datetime) -> date:
    return now_ist.date() if now_ist.time() >= DAY_CANDLE_FINAL_AFTER else now_ist.date() - timedelta(days=1)


def years_ago(d: date, years: int) -> date:
    return d.replace(year=d.year - years, day=min(d.day, 28))


def find_adjustment(symbol: str, new: pd.DataFrame, stored: dict, tolerance: float) -> dict | None:
    """Compare fresh closes with stored closes for the same days. A big gap means
    Kite has re-adjusted history (split/bonus)."""
    for row in new.itertuples():
        old_close = stored.get((symbol, row.trade_date))
        if old_close and row.close:
            ratio = row.close / old_close
            if abs(ratio - 1) > tolerance:
                return {"symbol": symbol, "check_date": row.trade_date, "old_close": float(old_close),
                        "new_close": float(row.close), "ratio": float(ratio)}
    return None


@dataclass
class RunSummary:
    run_id: str = ""
    status: str = "running"
    planned: int = 0
    ok: int = 0
    refreshed: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    rows_written: int = 0
    portfolio: dict = field(default_factory=dict)
    quotes: int = 0
    nse_rows: int = 0
    coverage: dict = field(default_factory=dict)
    message: str = ""


def _error(run_id, stage, symbol, exc) -> dict:
    return {"run_id": run_id, "logged_at": datetime.now(timezone.utc), "stage": stage, "symbol": symbol,
            "error_type": type(exc).__name__, "message": str(exc)[:2000]}


ALL_STEPS = ("nse", "instruments", "candles", "indices", "quotes", "portfolio", "coverage")


def run_daily(settings, fetcher, store, full=False, only_symbols=None, limit=None,
              steps=None, now_ist: datetime | None = None) -> RunSummary:
    """steps: which parts run. The instrument list always runs, because every
    other step needs it to look up stocks."""
    steps = set(steps or settings.steps) | {"instruments"}
    summary = RunSummary(run_id=datetime.now(IST).strftime("%Y%m%d-%H%M") + "-" + uuid.uuid4().hex[:6])
    run_id = summary.run_id
    now_ist = now_ist or datetime.now(IST)
    end_day = last_complete_day(now_ist)
    history_start = years_ago(end_day, settings.history_years)
    errors: list[dict] = []

    store.abandon_stale_runs()
    store.start_run(run_id, "daily")
    log.info("Run %s started. Candles up to %s.", run_id, end_day)

    try:
        user_id = fetcher.check_session()
        log.info("Kite login OK (user %s).", user_id)

        # ---- 2 & 3: master data ----
        log.info("Steps this run: %s", ", ".join(s for s in ALL_STEPS if s in steps))
        # NSE equity list: copy new download days from your existing download log
        if "nse" in steps:
            try:
                summary.nse_rows = store.copy_nse_log(settings.nse_source_table)
                log.info("NSE list: %d new rows copied from your download log.", summary.nse_rows)
            except Exception as e:
                errors.append(_error(run_id, "nse", None, e))
                log.error("Copying the NSE list failed: %s", e)

        instruments = fetcher.nse_instruments()
        store.save_instruments(instruments, now_ist.date(), run_id)
        store.build_master()  # NSE list + Kite list -> stock_master and stock_change_log
        if settings.universe_file.strip().upper() == "MASTER":
            stocks = store.master_universe()
        else:
            stocks = load_universe(settings.universe_file, settings.universe_name,
                                   instruments[instruments["segment"] == "NSE"])
            stocks["isin"] = None
        store.save_universe(stocks, now_ist.date(), run_id, settings.universe_name)
        indices = load_indices(settings.index_list, instruments)
        indices["isin"] = None
        if not indices.empty:
            store.save_universe(indices, now_ist.date(), run_id, "INDICES")
        log.info("Stock master: %d NSE stocks and indices. Tracking %d stocks and %d indices.",
                 len(instruments), len(stocks), len(indices))

        parts = []
        if "candles" in steps:
            parts.append(stocks)
        if "indices" in steps:
            parts.append(indices)
        universe = pd.concat(parts, ignore_index=True) if parts else stocks.head(0)
        if only_symbols:
            universe = universe[universe["symbol"].isin([s.upper() for s in only_symbols])]
        if limit:
            universe = universe.head(limit)
        summary.planned = len(universe)

        # ---- 4: prices ----
        marks = {} if full else store.watermarks()
        stored = {} if full else store.recent_closes(end_day - timedelta(days=settings.overlap_days * 2 + 10))
        adjustments: list[dict] = []
        batch_frames, batch_replace, batch_hist = [], [], []
        batch_id = 0

        def flush():
            nonlocal batch_id
            if not batch_hist:
                return
            batch_id += 1
            candles = pd.concat(batch_frames, ignore_index=True) if batch_frames else pd.DataFrame()
            try:
                summary.rows_written += store.write_batch(run_id, batch_id, candles, list(batch_replace),
                                                          pd.DataFrame(batch_hist))
            except Exception as e:  # BigQuery problem: these stocks are retried next run
                errors.append(_error(run_id, "bigquery", None, e))
                bad = [h["symbol"] for h in batch_hist if h["status"] == "success"]
                summary.failed += bad
                summary.ok -= len(bad)
                log.error("Writing batch %d failed: %s", batch_id, e)
            batch_frames.clear()
            batch_replace.clear()
            batch_hist.clear()

        for i, row in enumerate(universe.itertuples(), start=1):
            symbol, token = row.symbol, int(row.instrument_token)
            started = clock.monotonic()
            mark = marks.get(symbol)
            action = "refresh" if full else ("initial" if mark is None else "incremental")
            start = history_start if mark is None or full else max(history_start, mark - timedelta(days=settings.overlap_days))
            hist = {"symbol": symbol, "instrument_token": token, "action": action,
                    "requested_from": start, "requested_to": end_day, "rows_fetched": 0,
                    "first_date": None, "last_date": None, "status": "success", "error_message": None,
                    "attempted_at": datetime.now(timezone.utc)}
            try:
                candles = fetcher.daily_candles(token, start, end_day)
                if action == "incremental":
                    adj = find_adjustment(symbol, candles, stored, settings.adjustment_tolerance)
                    if adj:
                        log.info("%s: prices re-adjusted by Kite (x%.4f). Reloading full history.", symbol, adj["ratio"])
                        adjustments.append({"run_id": run_id, "detected_at": datetime.now(timezone.utc), **adj})
                        candles = fetcher.daily_candles(token, history_start, end_day)
                        hist.update(action="refresh", requested_from=history_start)
                        summary.refreshed.append(symbol)
                if hist["action"] == "refresh":
                    batch_replace.append(symbol)
                if not candles.empty:
                    batch_frames.append(candles.assign(symbol=symbol, exchange="NSE", instrument_token=token,
                                                       isin=row.isin))
                    hist.update(rows_fetched=len(candles), first_date=candles["trade_date"].min(),
                                last_date=candles["trade_date"].max())
                summary.ok += 1
            except KiteLoginNeeded:
                flush()  # save the stocks already done before stopping
                raise
            except Exception as e:  # one bad stock never stops the run
                log.error("%s failed: %s", symbol, e)
                hist.update(status="failed", error_message=str(e)[:1000])
                errors.append(_error(run_id, "candles", symbol, e))
                summary.failed.append(symbol)
            hist["duration_seconds"] = round(clock.monotonic() - started, 2)
            batch_hist.append(hist)

            if i % settings.batch_size == 0:
                flush()
                log.info("Progress: %d/%d stocks, %d rows written.", i, summary.planned, summary.rows_written)
        flush()
        store.log_adjustments(adjustments)

        # ---- 5: quote snapshot (circuit limits, VWAP, buy/sell quantity) ----
        if "quotes" in steps and not stocks.empty:
            try:
                symbols = stocks["symbol"].tolist()
                if only_symbols:
                    symbols = [x for x in symbols if x in {s.upper() for s in only_symbols}]
                if limit:
                    symbols = symbols[:limit]
                rows = fetcher.quotes(symbols)
                summary.quotes = store.save_quotes(quote_frame(rows, now_ist.date(), run_id), now_ist.date())
                log.info("Quote snapshot saved for %d stocks.", summary.quotes)
            except KiteLoginNeeded:
                raise
            except Exception as e:
                errors.append(_error(run_id, "quotes", None, e))
                log.error("Quote snapshot failed: %s", e)

        # ---- 6: portfolio ----
        if "portfolio" in steps:
            try:
                frames = portfolio_frames(fetcher.portfolio(), now_ist.date(), run_id, datetime.now(timezone.utc))
                summary.portfolio = store.save_portfolio(frames, now_ist.date())
                log.info("Portfolio saved: %s", summary.portfolio)
            except Exception as e:
                errors.append(_error(run_id, "portfolio", None, e))
                log.error("Portfolio snapshot failed: %s", e)

        # ---- 7: daily coverage check ----
        if "coverage" in steps:
            try:
                summary.coverage = store.update_coverage(end_day)
                log.info("Coverage %s: %s", end_day, summary.coverage)
            except Exception as e:
                errors.append(_error(run_id, "coverage", None, e))
                log.error("Coverage check failed: %s", e)

        summary.status = "success" if not errors else "partial"
        summary.message = (f"{summary.ok} stocks/indices ok, {len(summary.failed)} failed, "
                           f"{len(summary.refreshed)} reloaded after split/bonus, {summary.quotes} quotes, "
                           f"coverage {summary.coverage.get('status', 'not run')}.")
    except KiteLoginNeeded as e:
        summary.status, summary.message = "failed", str(e)
        errors.append(_error(run_id, "login", None, e))
    except Exception as e:
        summary.status, summary.message = "failed", f"{type(e).__name__}: {e}"
        errors.append(_error(run_id, "run", None, e))
        log.error(traceback.format_exc())
    finally:
        try:
            store.log_errors(errors)
        finally:
            store.finish_run(run_id, summary.status, summary.planned, summary.ok, len(summary.failed),
                             len(summary.refreshed), summary.rows_written, summary.message)
    log.info("Run %s finished: %s. %s", run_id, summary.status.upper(), summary.message)
    return summary
