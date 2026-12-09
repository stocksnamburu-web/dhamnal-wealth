-- Queries to try in the BigQuery console. Replace YOUR_PROJECT with your project id.

-- How much price data do we hold?
SELECT COUNT(DISTINCT symbol) AS stocks, COUNT(*) AS rows, MIN(trade_date) AS first_day, MAX(trade_date) AS last_day
FROM `YOUR_PROJECT.kite_core.daily_ohlcv`;

-- Health of every tracked stock (look for anything not OK)
SELECT * FROM `YOUR_PROJECT.kite_analytics.v_stock_overview` WHERE health != 'OK';

-- Last runs
SELECT * FROM `YOUR_PROJECT.kite_analytics.v_recent_runs`;

-- Errors from the last 7 days
SELECT * FROM `YOUR_PROJECT.kite_ops.error_log`
WHERE logged_at > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) ORDER BY logged_at DESC;

-- Every load attempt for one stock
SELECT * FROM `YOUR_PROJECT.kite_ops.symbol_load_history` WHERE symbol = 'TCS' ORDER BY attempted_at DESC;

-- New 52-week highs today on 2x average volume
SELECT symbol, close, high_52w, volume_ratio_20
FROM `YOUR_PROJECT.kite_analytics.v_daily_indicators`
WHERE trade_date = (SELECT MAX(trade_date) FROM `YOUR_PROJECT.kite_core.daily_ohlcv`)
  AND close >= high_52w * 0.995 AND volume_ratio_20 >= 2
ORDER BY volume_ratio_20 DESC;

-- Your holdings today
SELECT * FROM `YOUR_PROJECT.kite_analytics.v_holdings_latest`;
