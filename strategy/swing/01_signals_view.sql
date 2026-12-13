-- Quiet-accumulation breakout: daily signals for every stock.
-- Reads only from dw_kite_market_data; writes only to dw_strategy.
-- Thresholds match the guide "Swing trading strategy basics".
CREATE SCHEMA IF NOT EXISTS `damnal-wealth.dw_strategy` OPTIONS (location = 'asia-south1');

CREATE OR REPLACE VIEW `damnal-wealth.dw_strategy.swing_signals_daily` AS
WITH base AS (
  SELECT
    f.TRADE_DATE, f.ISIN_NUMBER, f.SYMBOL, f.NAME_OF_COMPANY, f.SERIES,
    f.OPEN, f.HIGH, f.LOW, f.CLOSE, f.VOLUME, f.DELIV_PER,
    -- Delivery quantity on the adjusted-volume basis, so splits/bonuses don't distort ratios
    f.VOLUME * f.DELIV_PER / 100 AS DELIV_QTY_ADJ,
    s.SECTOR
  FROM `damnal-wealth.dw_kite_market_data.stocks_daily_full` f
  LEFT JOIN `damnal-wealth.dw_kite_market_data.stock_sector` s
    ON s.ISIN_NUMBER = f.ISIN_NUMBER AND s.IS_CURRENT
  WHERE (f.SERIES IS NULL OR f.SERIES NOT IN ('SM', 'ST'))   -- skip SME boards
    AND f.CLOSE > 0 AND f.VOLUME > 0
),
ind AS (
  SELECT
    *,
    ROW_NUMBER() OVER w AS rn,
    AVG(CLOSE) OVER w50 AS sma50,
    AVG(CLOSE) OVER w200 AS sma200,
    COUNT(*) OVER w200 AS n200,
    MAX(HIGH) OVER w252 AS high_252,
    COUNT(*) OVER w252 AS n252,
    AVG(VOLUME) OVER w10 AS vol10,
    AVG(VOLUME) OVER wbase AS vol_base,            -- 50 days ending 10 days ago
    AVG(VOLUME) OVER w50prev AS vol50_prev,        -- 50 days before today
    AVG(DELIV_QTY_ADJ) OVER w10 AS dq10,
    AVG(DELIV_QTY_ADJ) OVER wbase AS dq_base,
    AVG(DELIV_PER) OVER w10 AS dp10,
    COUNT(DELIV_PER) OVER w10 AS n_dp10,
    MAX(CLOSE) OVER w10 AS cmax10,
    MIN(CLOSE) OVER w10 AS cmin10,
    LAG(CLOSE, 10) OVER w AS close_10ago,
    LAG(CLOSE, 20) OVER w AS close_20ago,
    LAG(CLOSE) OVER w AS prev_close,
    MAX(HIGH) OVER w15 AS hi15,
    MIN(LOW) OVER w15 AS lo15,
    MAX(HIGH) OVER w15prev AS hi15_prev,
    MIN(LOW) OVER w10prev AS lo10_prev,
    AVG(CLOSE * VOLUME) OVER w50 AS turnover50
  FROM base
  WINDOW
    w AS (PARTITION BY ISIN_NUMBER ORDER BY TRADE_DATE),
    w10 AS (w ROWS BETWEEN 9 PRECEDING AND CURRENT ROW),
    w15 AS (w ROWS BETWEEN 14 PRECEDING AND CURRENT ROW),
    w15prev AS (w ROWS BETWEEN 15 PRECEDING AND 1 PRECEDING),
    w10prev AS (w ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING),
    w50 AS (w ROWS BETWEEN 49 PRECEDING AND CURRENT ROW),
    w50prev AS (w ROWS BETWEEN 50 PRECEDING AND 1 PRECEDING),
    wbase AS (w ROWS BETWEEN 59 PRECEDING AND 10 PRECEDING),
    w200 AS (w ROWS BETWEEN 199 PRECEDING AND CURRENT ROW),
    w252 AS (w ROWS BETWEEN 251 PRECEDING AND CURRENT ROW)
),
ind2 AS (
  SELECT
    *,
    LAG(sma50) OVER (PARTITION BY ISIN_NUMBER ORDER BY TRADE_DATE) AS prev_sma50,
    LAG(sma200) OVER (PARTITION BY ISIN_NUMBER ORDER BY TRADE_DATE) AS prev_sma200,
    SAFE_DIVIDE(CLOSE, close_20ago) - 1 AS ret20
  FROM ind
),
sector_day AS (
  SELECT
    TRADE_DATE, SECTOR,
    COUNT(*) AS sector_n,
    APPROX_QUANTILES(ret20, 2)[OFFSET(1)] AS sector_median_ret20,
    AVG(IF(CLOSE > sma50, 1, 0)) AS sector_pct_above_sma50
  FROM ind2
  WHERE SECTOR IS NOT NULL AND ret20 IS NOT NULL AND rn >= 50
  GROUP BY 1, 2
),
sig AS (
  SELECT
    i.*,
    sd.sector_n, sd.sector_median_ret20, sd.sector_pct_above_sma50,
    -- Signal 1: quiet accumulation
    (n_dp10 = 10 AND vol_base > 0 AND dq_base > 0
      AND vol10 >= 1.5 * vol_base
      AND dq10 >= 1.5 * dq_base
      AND dp10 >= 50
      AND ABS(SAFE_DIVIDE(CLOSE, close_10ago) - 1) <= 0.03
      AND SAFE_DIVIDE(cmax10, cmin10) - 1 <= 0.07) AS s1_accumulation,
    -- Signal 2: coiled spring near the 52-week high
    (n252 >= 250
      AND CLOSE >= 0.90 * high_252
      AND SAFE_DIVIDE(hi15, lo15) - 1 <= 0.08) AS s2_coiled_spring,
    -- Signal 3a / 3b: heavy-volume cross of SMA 50 / SMA 200
    (rn > 50 AND prev_close <= prev_sma50 AND CLOSE > sma50
      AND VOLUME >= 2 * vol50_prev
      AND (CLOSE - LOW) >= 0.5 * (HIGH - LOW)) AS s3a_cross_sma50,
    (n200 >= 200 AND rn > 200 AND prev_close <= prev_sma200 AND CLOSE > sma200
      AND VOLUME >= 2 * vol50_prev
      AND (CLOSE - LOW) >= 0.5 * (HIGH - LOW)) AS s3b_cross_sma200,
    -- Range breakout trigger: close above the prior 15-day high on 1.5x volume
    (rn > 50 AND CLOSE > hi15_prev AND VOLUME >= 1.5 * vol50_prev) AS t_range_breakout,
    -- Signal 4: sector momentum
    (sd.sector_n >= 5
      AND sd.sector_median_ret20 >= 0.05
      AND sd.sector_pct_above_sma50 >= 0.5) AS s4_sector_momentum,
    (turnover50 >= 5e7 AND CLOSE >= 20) AS is_liquid   -- avg >= Rs 5 crore/day
  FROM ind2 i
  LEFT JOIN sector_day sd USING (TRADE_DATE, SECTOR)
)
SELECT
  *,
  CAST(IFNULL(s1_accumulation, FALSE) AS INT64)
    + CAST(IFNULL(s2_coiled_spring, FALSE) AS INT64)
    + CAST(IFNULL(s4_sector_momentum, FALSE) AS INT64) AS setup_score,
  (IFNULL(s3a_cross_sma50, FALSE) OR IFNULL(s3b_cross_sma200, FALSE)
    OR IFNULL(t_range_breakout, FALSE)) AS any_trigger
FROM sig;
