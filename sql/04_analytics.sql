-- =====================================================================
-- LAYER 3: ANALYTICS  (dataset {analytics})
-- Views: saved queries that BigQuery runs when you open them.
-- Nothing is stored, so they are always up to date.
-- =====================================================================

-- Indicators per stock per day. Phase 2 (patterns) builds on this.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_daily_indicators` AS
WITH base AS (
  SELECT d.*, LAG(close) OVER (PARTITION BY symbol ORDER BY trade_date) AS prev_close
  FROM `{project}.{core}.daily_ohlcv` AS d
),
with_tr AS (
  SELECT *,
    GREATEST(high - low,
             ABS(high - IFNULL(prev_close, close)),
             ABS(low  - IFNULL(prev_close, close))) AS true_range
  FROM base
)
SELECT
  trade_date, symbol, isin, instrument_token, open, high, low, close, volume, prev_close,
  SAFE_DIVIDE(close - prev_close, prev_close)     AS daily_return,
  AVG(close)  OVER w20  AS sma_20,
  AVG(close)  OVER w50  AS sma_50,
  AVG(close)  OVER w200 AS sma_200,
  AVG(volume) OVER w20  AS avg_volume_20,
  SAFE_DIVIDE(volume, AVG(volume) OVER w20) AS volume_ratio_20,
  AVG(true_range) OVER w14 AS atr_14,
  MAX(high) OVER w252 AS high_52w,
  MIN(low)  OVER w252 AS low_52w,
  SAFE_DIVIDE(close, MAX(high) OVER w252) AS pct_of_52w_high,
  COUNT(*) OVER w200 AS bars_in_200
FROM with_tr
WINDOW
  w14  AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 13  PRECEDING AND CURRENT ROW),
  w20  AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 19  PRECEDING AND CURRENT ROW),
  w50  AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 49  PRECEDING AND CURRENT ROW),
  w200 AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW),
  w252 AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW);

-- One row per tracked stock: master data + how much data we hold + health.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_stock_overview` AS
WITH latest_day AS (SELECT MAX(last_date) AS d FROM `{project}.{ops}.symbol_status`)
SELECT
  u.universe_name, u.symbol, i.name, u.industry, i.instrument_token,
  s.first_date, s.last_date,
  DATE_DIFF((SELECT d FROM latest_day), s.last_date, DAY) AS days_behind,
  s.last_status, s.consecutive_failures, s.last_error, s.last_success_at,
  CASE
    WHEN s.symbol IS NULL THEN 'NOT LOADED YET'
    WHEN s.consecutive_failures >= 3 THEN 'NEEDS ATTENTION'
    WHEN DATE_DIFF((SELECT d FROM latest_day), s.last_date, DAY) > 5 THEN 'STALE'
    ELSE 'OK'
  END AS health
FROM (
  SELECT symbol, ANY_VALUE(instrument_token) AS instrument_token, ANY_VALUE(industry) AS industry,
         STRING_AGG(DISTINCT universe_name, ', ') AS universe_name
  FROM `{project}.{core}.universe_membership` WHERE is_current GROUP BY symbol
) u
LEFT JOIN `{project}.{core}.dim_instrument` i
  ON i.instrument_token = u.instrument_token AND i.is_current
LEFT JOIN `{project}.{ops}.symbol_status` s ON s.symbol = u.symbol;

-- Last 30 runs, newest first, with duration in minutes.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_recent_runs` AS
SELECT run_id, job_name, status, started_at, finished_at,
       ROUND(TIMESTAMP_DIFF(finished_at, started_at, SECOND) / 60, 1) AS minutes,
       symbols_planned, symbols_ok, symbols_failed, symbols_refreshed, rows_written, message
FROM `{project}.{ops}.pipeline_runs`
ORDER BY started_at DESC
LIMIT 30;

-- Changes to the stock master: new listings, renames, delistings.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_instrument_changes` AS
SELECT symbol, name, instrument_token, valid_from, valid_to, is_current,
       IF(is_current, 'current', 'closed (changed or delisted)') AS state
FROM `{project}.{core}.dim_instrument`
WHERE instrument_token IN (
  SELECT instrument_token FROM `{project}.{core}.dim_instrument`
  GROUP BY instrument_token HAVING COUNT(*) > 1 OR LOGICAL_AND(NOT is_current)
)
ORDER BY symbol, valid_from;

-- Your holdings as of the latest snapshot.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_holdings_latest` AS
SELECT snapshot_date, symbol, quantity, average_price, last_price,
       ROUND(quantity * average_price, 2) AS invested,
       ROUND(quantity * last_price, 2)    AS current_value,
       pnl, day_change_percentage
FROM `{project}.{raw}.holdings_snapshot`
WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM `{project}.{raw}.holdings_snapshot`)
QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY loaded_at DESC) = 1;

-- Indices (Nifty 50, Nifty 500, sector indices) with returns over common periods.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_index_daily` AS
SELECT
  d.trade_date, d.symbol AS index_name, d.open, d.high, d.low, d.close,
  SAFE_DIVIDE(d.close, LAG(d.close, 1)   OVER w) - 1 AS ret_1d,
  SAFE_DIVIDE(d.close, LAG(d.close, 5)   OVER w) - 1 AS ret_1w,
  SAFE_DIVIDE(d.close, LAG(d.close, 21)  OVER w) - 1 AS ret_1m,
  SAFE_DIVIDE(d.close, LAG(d.close, 63)  OVER w) - 1 AS ret_3m,
  SAFE_DIVIDE(d.close, LAG(d.close, 252) OVER w) - 1 AS ret_1y,
  AVG(d.close) OVER (w ROWS BETWEEN 49 PRECEDING AND CURRENT ROW)  AS sma_50,
  AVG(d.close) OVER (w ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma_200
FROM `{project}.{core}.daily_ohlcv` d
JOIN `{project}.{core}.dim_instrument` i
  ON i.instrument_token = d.instrument_token AND i.is_current AND i.segment = 'INDICES'
WINDOW w AS (PARTITION BY d.symbol ORDER BY d.trade_date);

-- THE MASTER VIEW: one row per tracked stock per trading day, every API side by side.
-- Joins on the stock and the date. "My ..." columns are empty on days you held/traded nothing.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_stock_day_master` AS
WITH stocks AS (
  SELECT symbol, ANY_VALUE(industry) AS industry, STRING_AGG(DISTINCT universe_name, ', ') AS lists
  FROM `{project}.{core}.universe_membership`
  WHERE is_current AND universe_name != 'INDICES'
  GROUP BY symbol
),
nifty AS (
  SELECT trade_date, close AS nifty50_close,
         SAFE_DIVIDE(close, LAG(close, 63) OVER (ORDER BY trade_date)) - 1 AS nifty50_ret_3m
  FROM `{project}.{core}.daily_ohlcv` WHERE symbol = 'NIFTY 50'
),
stock_ret AS (
  SELECT symbol, trade_date,
         SAFE_DIVIDE(close, LAG(close, 63) OVER (PARTITION BY symbol ORDER BY trade_date)) - 1 AS ret_3m
  FROM `{project}.{core}.daily_ohlcv`
),
quotes AS (
  SELECT * FROM `{project}.{raw}.quote_snapshot` WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (PARTITION BY snapshot_date, symbol ORDER BY captured_at DESC) = 1
),
holdings AS (
  SELECT snapshot_date, symbol, SUM(quantity + IFNULL(t1_quantity, 0)) AS held_qty,
         ANY_VALUE(average_price) AS avg_buy_price, SUM(pnl) AS holding_pnl
  FROM `{project}.{raw}.holdings_snapshot` GROUP BY snapshot_date, symbol
),
positions AS (
  SELECT snapshot_date, symbol, SUM(quantity) AS position_qty, SUM(pnl) AS position_pnl
  FROM `{project}.{raw}.positions_snapshot` GROUP BY snapshot_date, symbol
),
trades AS (
  SELECT snapshot_date, symbol,
         SUM(IF(transaction_type = 'BUY', quantity, 0))  AS bought_qty,
         SUM(IF(transaction_type = 'SELL', quantity, 0)) AS sold_qty,
         SAFE_DIVIDE(SUM(IF(transaction_type = 'BUY', quantity * average_price, 0)),
                     SUM(IF(transaction_type = 'BUY', quantity, 0)))  AS avg_buy_fill,
         SAFE_DIVIDE(SUM(IF(transaction_type = 'SELL', quantity * average_price, 0)),
                     SUM(IF(transaction_type = 'SELL', quantity, 0))) AS avg_sell_fill
  FROM `{project}.{raw}.trades_daily` GROUP BY snapshot_date, symbol
)
SELECT
  -- Who
  x.trade_date, x.symbol, x.isin, x.instrument_token, i.name, s.industry, s.lists,
  -- Price
  x.open, x.high, x.low, x.close, x.volume, x.prev_close, x.daily_return,
  -- Signals
  x.sma_20, x.sma_50, x.sma_200, x.atr_14, x.avg_volume_20, x.volume_ratio_20,
  x.high_52w, x.low_52w, x.pct_of_52w_high, x.bars_in_200,
  -- Versus the market
  r.ret_3m, n.nifty50_ret_3m, r.ret_3m - n.nifty50_ret_3m AS rs_3m_vs_nifty50,
  -- After-close quote
  q.average_price AS vwap, q.buy_quantity, q.sell_quantity,
  q.lower_circuit_limit, q.upper_circuit_limit,
  -- My holding and position
  h.held_qty, h.avg_buy_price, h.holding_pnl, p.position_qty, p.position_pnl,
  -- My activity
  t.bought_qty, t.sold_qty, t.avg_buy_fill, t.avg_sell_fill
FROM `{project}.{analytics}.v_daily_indicators` x
JOIN stocks s ON s.symbol = x.symbol
LEFT JOIN `{project}.{core}.dim_instrument` i ON i.instrument_token = x.instrument_token AND i.is_current
LEFT JOIN stock_ret r ON r.symbol = x.symbol AND r.trade_date = x.trade_date
LEFT JOIN nifty n ON n.trade_date = x.trade_date
LEFT JOIN quotes q ON q.symbol = x.symbol AND q.snapshot_date = x.trade_date
LEFT JOIN holdings h ON h.symbol = x.symbol AND h.snapshot_date = x.trade_date
LEFT JOIN positions p ON p.symbol = x.symbol AND p.snapshot_date = x.trade_date
LEFT JOIN trades t ON t.symbol = x.symbol AND t.snapshot_date = x.trade_date;

-- Price-data health for every stock in the master (by ISIN).
CREATE OR REPLACE VIEW `{project}.{analytics}.v_stock_coverage` AS
WITH td AS (
  SELECT trade_date, ROW_NUMBER() OVER (ORDER BY trade_date) AS rn
  FROM (SELECT DISTINCT trade_date FROM `{project}.{core}.daily_ohlcv` WHERE isin IS NOT NULL)
),
last_td AS (SELECT MAX(rn) AS n, MAX(trade_date) AS d FROM td),
px AS (
  SELECT isin, MIN(trade_date) AS first_price_date, MAX(trade_date) AS last_price_date, COUNT(*) AS price_days
  FROM `{project}.{core}.daily_ohlcv` WHERE isin IS NOT NULL GROUP BY isin
)
SELECT
  m.isin, m.symbol, m.company_name, m.series, m.status, m.on_kite, m.kite_symbol, m.instrument_token,
  px.first_price_date, px.last_price_date, px.price_days,
  (SELECT n FROM last_td) - t.rn AS trading_days_missed,
  CASE
    WHEN m.status = 'ENDED' THEN 'ENDED'
    WHEN NOT m.on_kite THEN 'NOT ON KITE'
    WHEN px.isin IS NULL THEN 'NO DATA'
    WHEN px.last_price_date = (SELECT d FROM last_td) THEN 'REGULAR'
    WHEN (SELECT n FROM last_td) - t.rn > 5 THEN 'STALE'
    ELSE 'LAGGING'
  END AS health
FROM `{project}.{core}.stock_master` m
LEFT JOIN px USING (isin)
LEFT JOIN td t ON t.trade_date = px.last_price_date;

-- Coverage history, newest first.
CREATE OR REPLACE VIEW `{project}.{analytics}.v_coverage_history` AS
SELECT * FROM `{project}.{ops}.coverage_daily` ORDER BY coverage_date DESC;
