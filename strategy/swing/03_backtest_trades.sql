-- Backtest: simulate every liquid trigger from 2021 onward with the guide's trade rules.
--   Entry  : next day's open; skipped if it gaps > 3% above the signal close
--   Stop   : low of the 15-day range (incl. signal day); skipped if > 8% below entry
--   Target : sell half at 2R (entry + 2 x risk)
--   Rest   : after the target, exit on a close below the prior 10-day low, or the stop
--   Time   : everything still open is sold at the close of the 20th trading day
--   Same-day stop and target: assume the stop came first (conservative)
--   Costs  : 0.5% round trip if 50-day avg turnover >= Rs 20 cr/day, else 1%
-- Each trigger is simulated on its own; variants and cool-downs are applied in 04_backtest_summary.sql.
CREATE OR REPLACE TABLE `damnal-wealth.dw_strategy.swing_bt_trades` AS
WITH d AS (
  SELECT ISIN_NUMBER, rn, TRADE_DATE, OPEN, HIGH, LOW, CLOSE, lo10_prev
  FROM `damnal-wealth.dw_strategy.swing_bt_daily`
),
cand AS (
  SELECT
    t.ISIN_NUMBER, t.SYMBOL, t.NAME_OF_COMPANY, t.SECTOR,
    t.TRADE_DATE AS signal_date, t.rn AS signal_rn, t.CLOSE AS signal_close,
    t.lo15 AS stop, t.turnover50,
    t.setup_score, t.watch_score, t.s1_recent, t.s2_recent, t.s4_recent,
    IFNULL(t.s3a_cross_sma50, FALSE) AS trig_sma50,
    IFNULL(t.s3b_cross_sma200, FALSE) AS trig_sma200,
    IFNULL(t.t_range_breakout, FALSE) AS trig_breakout,
    n.OPEN AS entry_price, n.TRADE_DATE AS entry_date
  FROM `damnal-wealth.dw_strategy.swing_bt_daily` t
  JOIN d n ON n.ISIN_NUMBER = t.ISIN_NUMBER AND n.rn = t.rn + 1
  WHERE t.is_liquid AND t.any_trigger AND t.TRADE_DATE >= '2021-01-01'
),
trades AS (
  SELECT
    *,
    entry_price - stop AS risk,
    entry_price + 2 * (entry_price - stop) AS target,
    IF(turnover50 >= 2e8, 0.005, 0.01) AS cost_pct
  FROM cand
  WHERE entry_price <= signal_close * 1.03
    AND entry_price > stop
    AND entry_price / stop - 1 <= 0.08
),
path AS (
  SELECT t.ISIN_NUMBER, t.signal_date, t.stop, t.target,
         p.rn - t.signal_rn AS k, p.TRADE_DATE, p.OPEN, p.HIGH, p.LOW, p.CLOSE, p.lo10_prev
  FROM trades t
  JOIN d p ON p.ISIN_NUMBER = t.ISIN_NUMBER
          AND p.rn BETWEEN t.signal_rn + 1 AND t.signal_rn + 20
),
ev AS (
  SELECT ISIN_NUMBER, signal_date,
    MIN(IF(LOW <= stop, k, NULL)) AS stop_k,
    MIN(IF(HIGH >= target, k, NULL)) AS tgt_k,
    MAX(k) AS max_k
  FROM path GROUP BY 1, 2
),
ev2 AS (
  SELECT e.ISIN_NUMBER, e.signal_date,
    ANY_VALUE(e.stop_k) AS stop_k, ANY_VALUE(e.tgt_k) AS tgt_k, ANY_VALUE(e.max_k) AS max_k,
    MIN(IF(p.k > e.tgt_k AND (p.LOW <= p.stop OR p.CLOSE < p.lo10_prev), p.k, NULL)) AS rest_k
  FROM ev e JOIN path p USING (ISIN_NUMBER, signal_date)
  GROUP BY 1, 2
),
legs AS (
  SELECT
    t.*, e.stop_k, e.tgt_k, e.max_k, e.rest_k,
    CASE
      WHEN e.stop_k IS NOT NULL AND (e.tgt_k IS NULL OR e.stop_k <= e.tgt_k) THEN 'stop'
      WHEN e.tgt_k IS NOT NULL THEN 'target'
      WHEN e.max_k = 20 THEN 'time'
      ELSE 'open'
    END AS path_type
  FROM trades t JOIN ev2 e USING (ISIN_NUMBER, signal_date)
),
priced AS (
  SELECT
    l.*,
    -- leg 1 (or the whole position when there is no target hit)
    CASE l.path_type
      WHEN 'stop' THEN LEAST(ps.OPEN, l.stop)
      WHEN 'target' THEN GREATEST(pt.OPEN, l.target)
      WHEN 'time' THEN p20.CLOSE
    END AS exit1_price,
    -- leg 2 (second half after target)
    CASE
      WHEN l.path_type <> 'target' THEN NULL
      WHEN l.rest_k IS NOT NULL AND pr.LOW <= l.stop THEN LEAST(pr.OPEN, l.stop)
      WHEN l.rest_k IS NOT NULL THEN pr.CLOSE
      WHEN l.max_k = 20 THEN p20.CLOSE
    END AS exit2_price,
    CASE l.path_type
      WHEN 'stop' THEN l.stop_k
      WHEN 'time' THEN 20
      WHEN 'target' THEN IF(l.rest_k IS NOT NULL, l.rest_k, IF(l.max_k = 20, 20, NULL))
    END AS days_held,
    CASE l.path_type
      WHEN 'stop' THEN ps.TRADE_DATE
      WHEN 'time' THEN p20.TRADE_DATE
      WHEN 'target' THEN COALESCE(pr.TRADE_DATE, p20.TRADE_DATE)
    END AS exit_date
  FROM legs l
  LEFT JOIN path ps ON ps.ISIN_NUMBER = l.ISIN_NUMBER AND ps.signal_date = l.signal_date AND ps.k = l.stop_k
  LEFT JOIN path pt ON pt.ISIN_NUMBER = l.ISIN_NUMBER AND pt.signal_date = l.signal_date AND pt.k = l.tgt_k
  LEFT JOIN path pr ON pr.ISIN_NUMBER = l.ISIN_NUMBER AND pr.signal_date = l.signal_date AND pr.k = l.rest_k
  LEFT JOIN path p20 ON p20.ISIN_NUMBER = l.ISIN_NUMBER AND p20.signal_date = l.signal_date AND p20.k = 20
)
SELECT
  * EXCEPT (exit1_price, exit2_price),
  exit1_price, exit2_price,
  IF(path_type = 'target', (exit1_price + exit2_price) / 2, exit1_price) AS avg_exit_price,
  IF(path_type = 'target', (exit1_price + exit2_price) / 2, exit1_price) / entry_price - 1 AS gross_return,
  IF(path_type = 'target', (exit1_price + exit2_price) / 2, exit1_price) / entry_price - 1 - cost_pct AS net_return,
  ((IF(path_type = 'target', (exit1_price + exit2_price) / 2, exit1_price) / entry_price - 1 - cost_pct)
     * entry_price) / risk AS net_r
FROM priced
WHERE path_type <> 'open'
  AND NOT (path_type = 'target' AND exit2_price IS NULL);
