-- =====================================================================
-- LAYER 1: RAW  (dataset {raw})
-- Exactly what Kite returned, stamped with the run that fetched it.
-- We only ever ADD rows here. It is our audit trail: if a number in the
-- core tables ever looks wrong, we can see what Kite actually sent.
-- =====================================================================

CREATE TABLE IF NOT EXISTS `{project}.{raw}.instruments_snapshot` (
  snapshot_date     DATE,
  run_id            STRING,
  instrument_token  INT64,
  exchange_token    STRING,
  symbol            STRING,
  name              STRING,
  exchange          STRING,
  segment           STRING,
  instrument_type   STRING,
  tick_size         FLOAT64,
  lot_size          INT64,
  loaded_at         TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Daily copy of the Kite instruments list (NSE cash equity only).");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.universe_snapshot` (
  snapshot_date     DATE,
  run_id            STRING,
  universe_name     STRING,
  symbol            STRING,
  instrument_token  INT64,
  industry          STRING,
  loaded_at         TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Daily copy of the stock list we track (e.g. Nifty 500).");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.daily_candles` (
  run_id            STRING,
  batch_id          INT64,
  fetched_at        TIMESTAMP,
  isin              STRING,
  symbol            STRING,
  exchange          STRING,
  instrument_token  INT64,
  trade_date        DATE,
  open              FLOAT64,
  high              FLOAT64,
  low               FLOAT64,
  close             FLOAT64,
  volume            INT64
)
PARTITION BY DATE(fetched_at)
CLUSTER BY run_id, symbol
OPTIONS (description = "Every daily candle Kite returned, per run. Kept 400 days.",
         partition_expiration_days = 400);

CREATE TABLE IF NOT EXISTS `{project}.{raw}.holdings_snapshot` (
  snapshot_date DATE, run_id STRING, symbol STRING, isin STRING,
  quantity INT64, t1_quantity INT64, average_price FLOAT64, last_price FLOAT64,
  close_price FLOAT64, pnl FLOAT64, day_change_percentage FLOAT64,
  raw_json STRING, loaded_at TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Your Zerodha holdings, one snapshot per day.");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.positions_snapshot` (
  snapshot_date DATE, run_id STRING, symbol STRING, product STRING,
  quantity INT64, average_price FLOAT64, last_price FLOAT64, pnl FLOAT64,
  raw_json STRING, loaded_at TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Your net positions, one snapshot per day.");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.orders_daily` (
  snapshot_date DATE, run_id STRING, order_id STRING, symbol STRING,
  transaction_type STRING, order_type STRING, product STRING, status STRING,
  quantity INT64, filled_quantity INT64, price FLOAT64, average_price FLOAT64,
  order_timestamp TIMESTAMP, raw_json STRING, loaded_at TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Orders you placed each day (Kite only keeps today's).");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.trades_daily` (
  snapshot_date DATE, run_id STRING, trade_id STRING, order_id STRING, symbol STRING,
  transaction_type STRING, product STRING, quantity INT64, average_price FLOAT64,
  fill_timestamp TIMESTAMP, raw_json STRING, loaded_at TIMESTAMP
)
PARTITION BY snapshot_date
OPTIONS (description = "Trades that filled each day. This is your trading journal.");

CREATE TABLE IF NOT EXISTS `{project}.{raw}.quote_snapshot` (
  snapshot_date       DATE,
  run_id              STRING,
  captured_at         TIMESTAMP,
  symbol              STRING,
  instrument_token    INT64,
  quote_time          TIMESTAMP,
  last_trade_time     TIMESTAMP,
  last_price          FLOAT64,
  last_quantity       INT64,
  volume              INT64,
  average_price       FLOAT64  OPTIONS(description = "VWAP: volume-weighted average price of the day"),
  buy_quantity        INT64    OPTIONS(description = "Total shares waiting to be bought"),
  sell_quantity       INT64    OPTIONS(description = "Total shares waiting to be sold"),
  net_change          FLOAT64,
  day_open            FLOAT64,
  day_high            FLOAT64,
  day_low             FLOAT64,
  prev_close          FLOAT64  OPTIONS(description = "Kite's ohlc.close = previous day's close"),
  lower_circuit_limit FLOAT64,
  upper_circuit_limit FLOAT64,
  depth_json          STRING   OPTIONS(description = "Top 5 bids and offers, as JSON")
)
PARTITION BY snapshot_date
CLUSTER BY symbol
OPTIONS (description = "Full Kite quote for each tracked stock, taken after the close each day.");

-- NSE's official equity list (EQUITY_L), one copy per download day.
-- Filled from your existing download log until your download script moves into this pipeline.
CREATE TABLE IF NOT EXISTS `{project}.{raw}.nse_equity_list_daily` (
  download_date     DATE,
  download_ts       TIMESTAMP,
  isin              STRING,
  symbol            STRING,
  company_name      STRING,
  series            STRING,
  listing_date      DATE,
  paid_up_value     INT64,
  market_lot        INT64,
  face_value        INT64,
  source            STRING,
  loaded_at         TIMESTAMP
)
PARTITION BY download_date
CLUSTER BY isin
OPTIONS (description = "Daily snapshot of NSE's equity list. One row per ISIN per download day.");
