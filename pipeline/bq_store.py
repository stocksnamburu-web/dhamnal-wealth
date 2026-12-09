"""Everything that reads from or writes to BigQuery.

Layers (each is its own BigQuery dataset):
  <prefix>_raw        exactly what Kite sent, append-only (audit trail)
  <prefix>_core       clean trusted tables: stock master, membership, daily prices
  <prefix>_analytics  views for analysis (indicators, health, holdings)
  <prefix>_ops        pipeline runs, per-stock status (watermarks), history, errors

Every write is safe to repeat: prices are MERGEd on (symbol, trade_date),
so running a day twice updates rows instead of duplicating them.
"""
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
MIN_INSTRUMENTS_FOR_MASTER_UPDATE = 1000  # safety: never "delist" everything on a bad download


class BigQueryStore:
    def __init__(self, settings):
        from google.cloud import bigquery
        self.bq = bigquery
        self.s = settings
        self.project = settings.gcp_project
        self.ds = settings.datasets
        self.client = bigquery.Client(project=self.project, location=settings.bq_location)

    # ---- helpers --------------------------------------------------------
    def t(self, layer: str, name: str) -> str:
        return f"`{self.project}.{self.ds[layer]}.{name}`"

    def _tid(self, layer: str, name: str) -> str:
        return f"{self.project}.{self.ds[layer]}.{name}"

    def _p(self, name, typ, value):
        return self.bq.ScalarQueryParameter(name, typ, value)

    def run_sql(self, sql: str, params: list | None = None):
        config = self.bq.QueryJobConfig(query_parameters=params or [])
        return self.client.query(sql, job_config=config).result()

    def append(self, layer: str, table: str, df: pd.DataFrame) -> None:
        if df is None or df.empty:
            return
        job_config = self.bq.LoadJobConfig(write_disposition="WRITE_APPEND")
        self.client.load_table_from_dataframe(df, self._tid(layer, table), job_config=job_config).result()

    # ---- setup ----------------------------------------------------------
    def ensure_tables(self) -> None:
        for name in self.ds.values():
            ds = self.bq.Dataset(f"{self.project}.{name}")
            ds.location = self.s.bq_location
            self.client.create_dataset(ds, exists_ok=True)
        for name in ("01_raw.sql", "02_core.sql", "03_ops.sql"):
            self._apply(name)
        self.build_master()          # creates stock_master + stock_change_log (empty at first)
        self._apply("04_analytics.sql")

    def _apply(self, name: str, params: list | None = None) -> None:
        sql = (SQL_DIR / name).read_text().format(project=self.project, **self.ds)
        self.run_sql(sql, params)
        log.info("Applied %s", name)

    # ---- NSE list and the combined stock master ---------------------------
    def copy_nse_log(self, source_table: str) -> int:
        """Copy new download days from your existing NSE download log."""
        dest = self.t("raw", "nse_equity_list_daily")
        before = list(self.run_sql(f"SELECT COUNT(*) AS n FROM {dest}"))[0].n
        self.run_sql(f"""
            INSERT INTO {dest} (download_date, download_ts, isin, symbol, company_name, series, listing_date,
                                paid_up_value, market_lot, face_value, source, loaded_at)
            SELECT DOWNLOAD_DATE, DOWNLOAD_TIMESTAMP, ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY, SERIES,
                   SAFE.PARSE_DATE('%d-%b-%Y', DATE_OF_LISTING), PAID_UP_VALUE, MARKET_LOT, FACE_VALUE,
                   'stocks_nsedownload_log', CURRENT_TIMESTAMP()
            FROM `{source_table}`
            WHERE DOWNLOAD_DATE > (SELECT IFNULL(MAX(download_date), DATE '1900-01-01') FROM {dest})
              AND ISIN_NUMBER IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY DOWNLOAD_DATE, ISIN_NUMBER
                                       ORDER BY LOG_SYNC_TIMESTAMP DESC, DOWNLOAD_TIMESTAMP DESC) = 1""")
        after = list(self.run_sql(f"SELECT COUNT(*) AS n FROM {dest}"))[0].n
        return after - before

    def build_master(self) -> None:
        self._apply("build_master.sql", [self._p("ended_after", "INT64", self.s.ended_after_days)])

    def master_universe(self) -> pd.DataFrame:
        rows = self.run_sql(f"""
            SELECT kite_symbol AS symbol, instrument_token, company_name AS name,
                   CAST(NULL AS STRING) AS industry, 'MASTER' AS universe_name, isin
            FROM {self.t('core', 'stock_master')}
            WHERE status != 'ENDED' AND on_kite
            -- if an ISIN change briefly leaves two ISINs on one symbol, use the one still on NSE's list
            QUALIFY ROW_NUMBER() OVER (PARTITION BY kite_symbol
                                       ORDER BY status = 'ACTIVE' DESC, last_seen DESC) = 1
            ORDER BY symbol""")
        return pd.DataFrame([dict(r.items()) for r in rows],
                            columns=["symbol", "instrument_token", "name", "industry", "universe_name", "isin"])

    def update_coverage(self, day: date) -> dict:
        m, ohlcv = self.t("core", "stock_master"), self.t("core", "daily_ohlcv")
        inst, cov = self.t("raw", "instruments_snapshot"), self.t("ops", "coverage_daily")
        self.run_sql(f"""
            MERGE {cov} T
            USING (
              WITH m AS (SELECT * FROM {m}),
              px AS (SELECT DISTINCT isin FROM {ohlcv} WHERE trade_date = @day AND isin IS NOT NULL),
              kite_now AS (
                SELECT DISTINCT symbol FROM {inst}
                WHERE segment = 'NSE' AND snapshot_date = (SELECT MAX(snapshot_date) FROM {inst})),
              prev AS (SELECT prices_received FROM {cov} WHERE coverage_date < @day
                       ORDER BY coverage_date DESC LIMIT 1),
              counts AS (
                SELECT
                  (SELECT MAX(download_date) FROM {self.t('raw', 'nse_equity_list_daily')}) AS nse_download_date,
                  COUNTIF(m.status = 'ACTIVE') AS nse_active,
                  COUNTIF(m.status = 'MISSING') AS nse_missing,
                  COUNTIF(m.status = 'ENDED') AS nse_ended_total,
                  COUNTIF(m.status != 'ENDED' AND m.on_kite) AS on_kite,
                  COUNTIF(m.status != 'ENDED' AND NOT m.on_kite) AS nse_only,
                  (SELECT COUNT(*) FROM kite_now k
                    WHERE k.symbol NOT IN (SELECT kite_symbol FROM m WHERE status != 'ENDED' AND kite_symbol IS NOT NULL)) AS kite_only,
                  COUNTIF(px.isin IS NOT NULL) AS prices_received,
                  COUNTIF(m.status != 'ENDED' AND m.on_kite AND px.isin IS NULL) AS prices_missing,
                  (SELECT COUNTIF(health = 'STALE') FROM {self.t('analytics', 'v_stock_coverage')}) AS stale_stocks,
                  (SELECT COUNT(*) FROM {ohlcv} WHERE trade_date = @day) AS any_prices
                FROM m LEFT JOIN px USING (isin)
              )
              SELECT @day AS coverage_date, c.*,
                c.prices_received - (SELECT prices_received FROM prev) AS change_from_prev,
                CASE
                  WHEN c.any_prices = 0 THEN 'NO TRADING'
                  WHEN c.prices_received < @min_ok THEN 'ERROR'
                  WHEN ABS(c.prices_received - IFNULL((SELECT prices_received FROM prev), c.prices_received)) > @max_jump
                    THEN 'WARNING'
                  ELSE 'OK'
                END AS status
              FROM counts c
            ) S
            ON T.coverage_date = S.coverage_date
            WHEN MATCHED THEN UPDATE SET
              nse_download_date = S.nse_download_date, nse_active = S.nse_active, nse_missing = S.nse_missing,
              nse_ended_total = S.nse_ended_total, on_kite = S.on_kite, nse_only = S.nse_only,
              kite_only = S.kite_only, prices_received = S.prices_received, prices_missing = S.prices_missing,
              stale_stocks = S.stale_stocks, change_from_prev = S.change_from_prev, status = S.status,
              updated_at = CURRENT_TIMESTAMP()
            WHEN NOT MATCHED THEN INSERT
              (coverage_date, nse_download_date, nse_active, nse_missing, nse_ended_total, on_kite, nse_only,
               kite_only, prices_received, prices_missing, stale_stocks, change_from_prev, status, updated_at)
              VALUES (S.coverage_date, S.nse_download_date, S.nse_active, S.nse_missing, S.nse_ended_total,
                      S.on_kite, S.nse_only, S.kite_only, S.prices_received, S.prices_missing, S.stale_stocks,
                      S.change_from_prev, S.status, CURRENT_TIMESTAMP())""",
                     [self._p("day", "DATE", day), self._p("min_ok", "INT64", self.s.coverage_min_stocks),
                      self._p("max_jump", "INT64", self.s.coverage_max_jump)])
        row = list(self.run_sql(f"SELECT * FROM {cov} WHERE coverage_date = @day", [self._p("day", "DATE", day)]))
        return dict(row[0].items()) if row else {}

    # ---- runs -------------------------------------------------------------
    def abandon_stale_runs(self) -> None:
        self.run_sql(f"""
            UPDATE {self.t('ops', 'pipeline_runs')}
            SET status = 'abandoned', finished_at = CURRENT_TIMESTAMP(),
                message = 'Stopped before finishing. A later run picked up where it left off.'
            WHERE status = 'running' AND started_at < TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 HOUR)""")

    def start_run(self, run_id: str, job_name: str) -> None:
        self.run_sql(f"""
            INSERT INTO {self.t('ops', 'pipeline_runs')} (run_id, job_name, started_at, status)
            VALUES (@run_id, @job, CURRENT_TIMESTAMP(), 'running')""",
                     [self._p("run_id", "STRING", run_id), self._p("job", "STRING", job_name)])

    def finish_run(self, run_id: str, status: str, planned: int, ok: int, failed: int,
                   refreshed: int, rows: int, message: str) -> None:
        self.run_sql(f"""
            UPDATE {self.t('ops', 'pipeline_runs')}
            SET finished_at = CURRENT_TIMESTAMP(), status = @status,
                symbols_planned = @planned, symbols_ok = @ok, symbols_failed = @failed,
                symbols_refreshed = @refreshed, rows_written = @rows, message = @message
            WHERE run_id = @run_id""",
                     [self._p("run_id", "STRING", run_id), self._p("status", "STRING", status),
                      self._p("planned", "INT64", planned), self._p("ok", "INT64", ok),
                      self._p("failed", "INT64", failed), self._p("refreshed", "INT64", refreshed),
                      self._p("rows", "INT64", rows), self._p("message", "STRING", message[:1000])])

    # ---- master data ------------------------------------------------------
    def save_instruments(self, df: pd.DataFrame, snap: date, run_id: str) -> None:
        if len(df) < MIN_INSTRUMENTS_FOR_MASTER_UPDATE:
            raise RuntimeError(f"Kite returned only {len(df)} instruments; refusing to update the stock master.")
        now = datetime.now(timezone.utc)
        self.append("raw", "instruments_snapshot", df.assign(snapshot_date=snap, run_id=run_id, loaded_at=now))
        raw, dim = self.t("raw", "instruments_snapshot"), self.t("core", "dim_instrument")
        cols = "instrument_token, exchange_token, symbol, name, exchange, segment, instrument_type, tick_size, lot_size"
        self.run_sql(f"""
            CREATE TEMP TABLE snap AS
            SELECT {cols},
              TO_HEX(MD5(TO_JSON_STRING(STRUCT(exchange_token, symbol, name, exchange, segment,
                                               instrument_type, tick_size, lot_size)))) AS row_hash
            FROM {raw}
            WHERE snapshot_date = @snap AND run_id = @run_id
            QUALIFY ROW_NUMBER() OVER (PARTITION BY instrument_token ORDER BY symbol) = 1;

            -- 1) close rows that changed or disappeared
            UPDATE {dim} d
            SET valid_to = DATE_SUB(@snap, INTERVAL 1 DAY), is_current = FALSE
            WHERE d.is_current AND NOT EXISTS (
              SELECT 1 FROM snap s WHERE s.instrument_token = d.instrument_token AND s.row_hash = d.row_hash);

            -- 2) open rows for new or changed instruments
            INSERT INTO {dim} ({cols}, row_hash, valid_from, valid_to, is_current, last_seen)
            SELECT {cols}, row_hash, @snap, DATE '9999-12-31', TRUE, @snap FROM snap s
            WHERE NOT EXISTS (SELECT 1 FROM {dim} d WHERE d.is_current AND d.instrument_token = s.instrument_token);

            -- 3) mark everything still listed as seen today
            UPDATE {dim} SET last_seen = @snap WHERE is_current;
        """, [self._p("snap", "DATE", snap), self._p("run_id", "STRING", run_id)])

    def save_universe(self, df: pd.DataFrame, snap: date, run_id: str, universe_name: str) -> None:
        now = datetime.now(timezone.utc)
        cols = ["universe_name", "symbol", "instrument_token", "industry"]
        self.append("raw", "universe_snapshot", df[cols].assign(snapshot_date=snap, run_id=run_id, loaded_at=now))
        raw, mem = self.t("raw", "universe_snapshot"), self.t("core", "universe_membership")
        self.run_sql(f"""
            CREATE TEMP TABLE snap AS
            SELECT DISTINCT universe_name, symbol, instrument_token, industry FROM {raw}
            WHERE snapshot_date = @snap AND run_id = @run_id;

            UPDATE {mem} m SET valid_to = DATE_SUB(@snap, INTERVAL 1 DAY), is_current = FALSE
            WHERE m.is_current AND m.universe_name = @uname
              AND NOT EXISTS (SELECT 1 FROM snap s WHERE s.symbol = m.symbol);

            INSERT INTO {mem} (universe_name, symbol, instrument_token, industry, valid_from, valid_to, is_current)
            SELECT universe_name, symbol, instrument_token, industry, @snap, DATE '9999-12-31', TRUE FROM snap s
            WHERE NOT EXISTS (SELECT 1 FROM {mem} m
                              WHERE m.is_current AND m.universe_name = s.universe_name AND m.symbol = s.symbol);
        """, [self._p("snap", "DATE", snap), self._p("run_id", "STRING", run_id),
              self._p("uname", "STRING", universe_name)])

    # ---- reading state ---------------------------------------------------
    def watermarks(self) -> dict[str, date]:
        rows = self.run_sql(f"SELECT symbol, last_date FROM {self.t('ops', 'symbol_status')} WHERE last_date IS NOT NULL")
        return {r.symbol: r.last_date for r in rows}

    def recent_closes(self, since: date) -> dict[tuple[str, date], float]:
        rows = self.run_sql(f"SELECT symbol, trade_date, close FROM {self.t('core', 'daily_ohlcv')} WHERE trade_date >= @since",
                            [self._p("since", "DATE", since)])
        return {(r.symbol, r.trade_date): r.close for r in rows}

    # ---- writing one batch of stocks ----------------------------------------
    def write_batch(self, run_id: str, batch_id: int, candles: pd.DataFrame,
                    replace_symbols: list[str], history: pd.DataFrame) -> int:
        """raw candles -> core prices -> per-stock history -> per-stock status.
        Once this returns, the batch is checkpointed: a crash later won't redo it."""
        fetched_at = datetime.now(timezone.utc)
        params = [self._p("d", "DATE", fetched_at.date()), self._p("run_id", "STRING", run_id),
                  self._p("batch_id", "INT64", batch_id)]
        rows = 0
        if not candles.empty:
            self.append("raw", "daily_candles", candles.assign(run_id=run_id, batch_id=batch_id, fetched_at=fetched_at))
            if replace_symbols:
                self.run_sql(f"DELETE FROM {self.t('core', 'daily_ohlcv')} WHERE symbol IN UNNEST(@s)",
                             [self.bq.ArrayQueryParameter("s", "STRING", replace_symbols)])
            self.run_sql(f"""
                MERGE {self.t('core', 'daily_ohlcv')} T
                USING (
                  SELECT * FROM {self.t('raw', 'daily_candles')}
                  WHERE DATE(fetched_at) = @d AND run_id = @run_id AND batch_id = @batch_id
                  QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, exchange, trade_date ORDER BY fetched_at DESC) = 1
                ) S
                ON T.symbol = S.symbol AND T.exchange = S.exchange AND T.trade_date = S.trade_date
                WHEN MATCHED THEN UPDATE SET
                  isin = IFNULL(S.isin, T.isin), instrument_token = S.instrument_token, open = S.open, high = S.high, low = S.low,
                  close = S.close, volume = S.volume, run_id = S.run_id, loaded_at = S.fetched_at
                WHEN NOT MATCHED THEN INSERT
                  (trade_date, isin, symbol, exchange, instrument_token, open, high, low, close, volume, run_id, loaded_at)
                  VALUES (S.trade_date, S.isin, S.symbol, S.exchange, S.instrument_token, S.open, S.high, S.low,
                          S.close, S.volume, S.run_id, S.fetched_at)""", params)
            rows = len(candles)

        self.append("ops", "symbol_load_history", history.assign(run_id=run_id, batch_id=batch_id))
        self.run_sql(f"""
            MERGE {self.t('ops', 'symbol_status')} T
            USING (
              SELECT * FROM {self.t('ops', 'symbol_load_history')}
              WHERE DATE(attempted_at) >= DATE_SUB(@d, INTERVAL 1 DAY) AND run_id = @run_id AND batch_id = @batch_id
            ) S
            ON T.symbol = S.symbol
            WHEN MATCHED AND S.status = 'success' THEN UPDATE SET
              instrument_token = S.instrument_token,
              first_date = IF(S.action IN ('initial', 'refresh'), IFNULL(S.first_date, T.first_date),
                              IFNULL(T.first_date, S.first_date)),
              last_date = IF(S.last_date IS NULL, T.last_date, GREATEST(S.last_date, IFNULL(T.last_date, S.last_date))),
              last_action = S.action, last_status = 'success', last_error = NULL, consecutive_failures = 0,
              last_attempt_at = S.attempted_at, last_success_at = S.attempted_at, last_run_id = S.run_id
            WHEN MATCHED THEN UPDATE SET
              last_action = S.action, last_status = 'failed', last_error = S.error_message,
              consecutive_failures = IFNULL(T.consecutive_failures, 0) + 1,
              last_attempt_at = S.attempted_at, last_run_id = S.run_id
            WHEN NOT MATCHED THEN INSERT
              (symbol, instrument_token, first_date, last_date, last_action, last_status, last_error,
               consecutive_failures, last_attempt_at, last_success_at, last_run_id)
              VALUES (S.symbol, S.instrument_token, S.first_date, S.last_date, S.action, S.status, S.error_message,
                      IF(S.status = 'failed', 1, 0), S.attempted_at,
                      IF(S.status = 'success', S.attempted_at, NULL), S.run_id)""", params)
        return rows

    # ---- logs -------------------------------------------------------------
    def log_errors(self, rows: list[dict]) -> None:
        self.append("ops", "error_log", pd.DataFrame(rows))

    def log_adjustments(self, rows: list[dict]) -> None:
        self.append("ops", "adjustment_log", pd.DataFrame(rows))

    # ---- portfolio ----------------------------------------------------------
    def save_portfolio(self, frames: dict[str, pd.DataFrame], snap: date) -> dict[str, int]:
        counts = {}
        for table, df in frames.items():
            self.run_sql(f"DELETE FROM {self.t('raw', table)} WHERE snapshot_date = @snap",
                         [self._p("snap", "DATE", snap)])
            self.append("raw", table, df)
            counts[table] = len(df)
        return counts

    def save_quotes(self, df: pd.DataFrame, snap: date) -> int:
        self.run_sql(f"DELETE FROM {self.t('raw', 'quote_snapshot')} WHERE snapshot_date = @snap",
                     [self._p("snap", "DATE", snap)])
        self.append("raw", "quote_snapshot", df)
        return len(df)

    # ---- status report ------------------------------------------------------
    def status_report(self) -> tuple[list, list]:
        runs = list(self.run_sql(f"SELECT * FROM {self.t('analytics', 'v_recent_runs')} LIMIT 5"))
        health = list(self.run_sql(f"""
            SELECT health, COUNT(*) AS stocks FROM {self.t('analytics', 'v_stock_overview')}
            GROUP BY health ORDER BY health"""))
        return runs, health
