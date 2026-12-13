-- Variant trades: each strategy variant keeps one trade per stock at a time
-- (a new signal within 20 trading days of the variant's previous signal on the same stock is skipped).
CREATE OR REPLACE TABLE `damnal-wealth.dw_strategy.swing_bt_variant_trades` AS
WITH v AS (
  SELECT variant, t.*
  FROM `damnal-wealth.dw_strategy.swing_bt_trades` t,
  UNNEST([
    STRUCT('A. Trigger only (no setup)' AS variant, TRUE AS ok),
    ('B. Main: setup score >= 2', t.watch_score >= 2),
    ('C. Require all 3 setups', t.watch_score = 3),
    ('D. Signal 1 accumulation only', t.s1_recent),
    ('E. Signal 2 coiled spring only', t.s2_recent),
    ('F. Signal 4 sector only', t.s4_recent),
    ('G. Main + SMA 50 cross trigger', t.watch_score >= 2 AND t.trig_sma50),
    ('H. Main + SMA 200 cross trigger', t.watch_score >= 2 AND t.trig_sma200),
    ('I. Main + range breakout trigger', t.watch_score >= 2 AND t.trig_breakout)
  ]) x
  WHERE x.ok
)
SELECT * EXCEPT (prev_rn)
FROM (
  SELECT *, LAG(signal_rn) OVER (PARTITION BY variant, ISIN_NUMBER ORDER BY signal_date) AS prev_rn
  FROM v
)
WHERE prev_rn IS NULL OR signal_rn - prev_rn > 20;

CREATE OR REPLACE VIEW `damnal-wealth.dw_strategy.swing_bt_summary` AS
SELECT
  variant,
  CASE WHEN signal_date < '2024-01-01' THEN '1. Build 2021-2023' ELSE '2. Test 2024-2026' END AS period,
  COUNT(*) AS trades,
  ROUND(AVG(IF(net_return > 0, 1, 0)) * 100, 1) AS win_rate_pct,
  ROUND(AVG(IF(net_return > 0, net_return, NULL)) * 100, 2) AS avg_win_pct,
  ROUND(AVG(IF(net_return <= 0, net_return, NULL)) * 100, 2) AS avg_loss_pct,
  ROUND(AVG(IF(net_return > 0, net_r, NULL)), 2) AS avg_win_r,
  ROUND(AVG(IF(net_return <= 0, net_r, NULL)), 2) AS avg_loss_r,
  ROUND(AVG(net_r), 3) AS expectancy_r,
  ROUND(AVG(net_return) * 100, 2) AS avg_net_return_pct,
  ROUND(AVG(days_held), 1) AS avg_days_held
FROM `damnal-wealth.dw_strategy.swing_bt_variant_trades`
GROUP BY 1, 2;
