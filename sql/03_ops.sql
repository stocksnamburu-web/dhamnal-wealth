-- =====================================================================
-- LAYER 4: OPS  (dataset {ops})
-- How the pipeline itself is doing: runs, per-stock status, errors.
-- =====================================================================

-- One row per run of the job.
CREATE TABLE IF NOT EXISTS `{project}.{ops}.pipeline_runs` (
  run_id            STRING,
  job_name          STRING,
  started_at        TIMESTAMP,
  finished_at       TIMESTAMP,
  status            STRING  OPTIONS(description = "running, success, partial, failed, abandoned"),
  symbols_planned   INT64,
  symbols_ok        INT64,
  symbols_failed    INT64,
  symbols_refreshed INT64,
  rows_written      INT64,
  message           STRING
)
OPTIONS (description = "Every pipeline run and how it ended.");

-- The current state of every stock: how far its data goes (the "watermark")
-- and whether the last attempt worked. The next run starts from last_date.
CREATE TABLE IF NOT EXISTS `{project}.{ops}.symbol_status` (
  symbol                STRING,
  instrument_token      INT64,
  first_date            DATE,
  last_date             DATE    OPTIONS(description = "Watermark: newest day we have"),
  last_action           STRING,
  last_status           STRING,
  last_error            STRING,
  consecutive_failures  INT64,
  last_attempt_at       TIMESTAMP,
  last_success_at       TIMESTAMP,
  last_run_id           STRING
)
CLUSTER BY symbol
OPTIONS (description = "One row per stock: data coverage and last load result.");

-- Every attempt to load every stock, forever.
CREATE TABLE IF NOT EXISTS `{project}.{ops}.symbol_load_history` (
  run_id            STRING,
  batch_id          INT64,
  symbol            STRING,
  instrument_token  INT64,
  action            STRING  OPTIONS(description = "initial, incremental, refresh, up_to_date"),
  requested_from    DATE,
  requested_to      DATE,
  rows_fetched      INT64,
  first_date        DATE,
  last_date         DATE,
  status            STRING  OPTIONS(description = "success or failed"),
  error_message     STRING,
  attempted_at      TIMESTAMP,
  duration_seconds  FLOAT64
)
PARTITION BY DATE(attempted_at)
CLUSTER BY symbol
OPTIONS (description = "History of every per-stock load attempt.");

CREATE TABLE IF NOT EXISTS `{project}.{ops}.error_log` (
  run_id      STRING,
  logged_at   TIMESTAMP,
  stage       STRING  OPTIONS(description = "instruments, universe, candles, bigquery, portfolio"),
  symbol      STRING,
  error_type  STRING,
  message     STRING
)
PARTITION BY DATE(logged_at)
OPTIONS (description = "Every error, with the stage and stock it happened on.");

CREATE TABLE IF NOT EXISTS `{project}.{ops}.adjustment_log` (
  run_id      STRING,
  detected_at TIMESTAMP,
  symbol      STRING,
  check_date  DATE,
  old_close   FLOAT64,
  new_close   FLOAT64,
  ratio       FLOAT64
)
OPTIONS (description = "Splits/bonuses spotted: Kite changed old prices, so history was reloaded.");

-- One row per day: how the NSE list, the Kite list and the price data line up.
CREATE TABLE IF NOT EXISTS `{project}.{ops}.coverage_daily` (
  coverage_date       DATE,
  nse_download_date   DATE    OPTIONS(description = "Latest NSE list used"),
  nse_active          INT64   OPTIONS(description = "Stocks on today's NSE list"),
  nse_missing         INT64   OPTIONS(description = "Gone from the NSE list for 1 to 4 download days"),
  nse_ended_total     INT64   OPTIONS(description = "Stocks marked ENDED so far"),
  on_kite             INT64   OPTIONS(description = "NSE stocks also on Kite"),
  nse_only            INT64   OPTIONS(description = "On NSE's list, not on Kite"),
  kite_only           INT64   OPTIONS(description = "On Kite (NSE cash segment), not on NSE's list"),
  prices_received     INT64   OPTIONS(description = "NSE stocks with a price for coverage_date"),
  prices_missing      INT64   OPTIONS(description = "On Kite but no price for coverage_date"),
  stale_stocks        INT64   OPTIONS(description = "No price for more than 5 trading days"),
  change_from_prev    INT64   OPTIONS(description = "prices_received minus the previous day's"),
  status              STRING  OPTIONS(description = "OK, WARNING, ERROR or NO TRADING"),
  message             STRING,
  updated_at          TIMESTAMP
)
OPTIONS (description = "Daily NSE vs Kite vs price-data coverage check.");
