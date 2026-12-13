-- Daily shortlist for the latest trading day.
--   status = 'BUY TRIGGER'  : watchlist stock (score >= 2 in the prior 10 days) fired a trigger today
--   status = 'WATCH'        : setup score >= 2 today, waiting for a trigger
-- Sizing assumes Rs 50,000 capital, 1% (Rs 500) risk per trade, max Rs 10,000 per stock.
CREATE OR REPLACE VIEW `damnal-wealth.dw_strategy.swing_screener_latest` AS
WITH last_day AS (
  SELECT MAX(TRADE_DATE) AS d FROM `damnal-wealth.dw_kite_market_data.stocks_daily_full`
),
today AS (
  SELECT s.*,
    GREATEST(IFNULL(MAX(s.setup_score) OVER (
      PARTITION BY s.ISIN_NUMBER ORDER BY s.TRADE_DATE ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING), 0), 0) AS watch_score
  FROM `damnal-wealth.dw_strategy.swing_signals_daily` s, last_day
  WHERE s.TRADE_DATE > DATE_SUB(last_day.d, INTERVAL 30 DAY)
)
SELECT
  t.TRADE_DATE, t.SYMBOL, t.NAME_OF_COMPANY, t.SECTOR,
  CASE
    WHEN t.any_trigger AND t.watch_score >= 2 AND t.CLOSE / t.lo15 - 1 <= 0.08 THEN 'BUY TRIGGER'
    WHEN t.any_trigger AND t.watch_score >= 2 THEN 'SKIP: stop wider than 8%'
    ELSE 'WATCH'
  END AS status,
  t.setup_score, t.watch_score,
  IFNULL(t.s1_accumulation, FALSE) AS s1_accumulation,
  IFNULL(t.s2_coiled_spring, FALSE) AS s2_coiled_spring,
  IFNULL(t.s4_sector_momentum, FALSE) AS s4_sector_momentum,
  IFNULL(t.s3a_cross_sma50, FALSE) AS trig_sma50_cross,
  IFNULL(t.s3b_cross_sma200, FALSE) AS trig_sma200_cross,
  IFNULL(t.t_range_breakout, FALSE) AS trig_range_breakout,
  ROUND(t.CLOSE, 2) AS close,
  ROUND(t.high_252, 2) AS high_52w,
  ROUND((t.CLOSE / t.high_252 - 1) * 100, 1) AS pct_from_52w_high,
  ROUND(t.dp10, 1) AS deliv_pct_10d,
  ROUND(SAFE_DIVIDE(t.vol10, t.vol_base), 2) AS vol_ratio_10d,
  ROUND(t.turnover50 / 1e7, 1) AS avg_turnover_cr,
  ROUND(t.lo15, 2) AS stop_15d_low,
  ROUND((t.CLOSE / t.lo15 - 1) * 100, 1) AS stop_distance_pct,
  -- position size if bought near today's close
  CAST(LEAST(FLOOR(500 / NULLIF(t.CLOSE - t.lo15, 0)), FLOOR(10000 / t.CLOSE)) AS INT64) AS shares_for_rs500_risk,
  ROUND(t.CLOSE + 2 * (t.CLOSE - t.lo15), 2) AS target_2r
FROM today t, last_day
WHERE t.TRADE_DATE = last_day.d
  AND t.is_liquid
  AND ((t.any_trigger AND t.watch_score >= 2) OR t.setup_score >= 2)
ORDER BY status, setup_score DESC, watch_score DESC, avg_turnover_cr DESC;
