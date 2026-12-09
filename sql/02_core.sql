-- =====================================================================
-- LAYER 2: CORE  (dataset {core})
-- Clean, de-duplicated, trusted tables. Analysis reads from here.
-- =====================================================================

-- Stock master with full history of changes (a "slowly changing dimension").
-- When a stock's name, symbol, tick size or lot size changes, the old row is
-- closed (valid_to set, is_current = FALSE) and a new row opens.
-- A stock that disappears from Kite (delisted) gets its row closed too.
CREATE TABLE IF NOT EXISTS `{project}.{core}.dim_instrument` (
  instrument_token  INT64,
  exchange_token    STRING,
  symbol            STRING,
  name              STRING,
  exchange          STRING,
  segment           STRING,
  instrument_type   STRING,
  tick_size         FLOAT64,
  lot_size          INT64,
  row_hash          STRING   OPTIONS(description = "Fingerprint used to spot changes"),
  valid_from        DATE,
  valid_to          DATE     OPTIONS(description = "9999-12-31 while current"),
  is_current        BOOL,
  last_seen         DATE     OPTIONS(description = "Last day Kite listed this row")
)
CLUSTER BY symbol
OPTIONS (description = "NSE stock master with change history.");

-- Which stocks are in which list (e.g. NIFTY500), and since when.
-- Shows joins and exits at each index rebalance.
CREATE TABLE IF NOT EXISTS `{project}.{core}.universe_membership` (
  universe_name     STRING,
  symbol            STRING,
  instrument_token  INT64,
  industry          STRING,
  valid_from        DATE,
  valid_to          DATE,
  is_current        BOOL
)
CLUSTER BY universe_name, symbol
OPTIONS (description = "Stock list membership with history.");

-- The main price table: one row per stock per trading day.
CREATE TABLE IF NOT EXISTS `{project}.{core}.daily_ohlcv` (
  trade_date        DATE      NOT NULL,
  isin              STRING             OPTIONS(description = "Links to stock_master. Empty for indices"),
  symbol            STRING    NOT NULL,
  exchange          STRING    NOT NULL,
  instrument_token  INT64,
  open              FLOAT64,
  high              FLOAT64,
  low               FLOAT64,
  close             FLOAT64,
  volume            INT64,
  run_id            STRING    OPTIONS(description = "Run that last wrote this row"),
  loaded_at         TIMESTAMP
)
PARTITION BY DATE_TRUNC(trade_date, MONTH)
CLUSTER BY symbol
OPTIONS (description = "Daily candles. Kite adjusts prices for splits and bonuses, not dividends.");
