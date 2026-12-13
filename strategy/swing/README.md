# Swing strategy: quiet-accumulation breakout

BigQuery SQL for the swing screener and its 2021–2026 backtest. Everything writes to the
`damnal-wealth.dw_strategy` dataset and only reads from `dw_kite_market_data`. No existing
job, table or the portal is touched.

Run in order (BigQuery console or `bq query --use_legacy_sql=false < file`):

| File | Creates | Notes |
| --- | --- | --- |
| `01_signals_view.sql` | dataset `dw_strategy`, view `swing_signals_daily` | All indicators and the 4 signals per stock per day |
| `02_screener_view.sql` | view `swing_screener_latest` | Today's shortlist: BUY TRIGGER / SKIP / WATCH, with stop, 2R target and share count for Rs 500 risk |
| `03_backtest_trades.sql` | table `swing_bt_trades` | Needs `swing_bt_daily` (below) first |
| `04_backtest_summary.sql` | table `swing_bt_variant_trades`, view `swing_bt_summary` | Results by variant, build 2021–23 vs test 2024–26 |

`swing_bt_daily` is a snapshot of the signals view plus look-back flags:

```sql
CREATE OR REPLACE TABLE `damnal-wealth.dw_strategy.swing_bt_daily`
PARTITION BY DATE_TRUNC(TRADE_DATE, MONTH) CLUSTER BY ISIN_NUMBER AS
SELECT v.*,
  MAX(setup_score) OVER wp AS watch_score,
  LOGICAL_OR(IFNULL(s1_accumulation, FALSE)) OVER wp AS s1_recent,
  LOGICAL_OR(IFNULL(s2_coiled_spring, FALSE)) OVER wp AS s2_recent,
  LOGICAL_OR(IFNULL(s4_sector_momentum, FALSE)) OVER wp AS s4_recent
FROM `damnal-wealth.dw_strategy.swing_signals_daily` v
WINDOW wp AS (PARTITION BY ISIN_NUMBER ORDER BY TRADE_DATE ROWS BETWEEN 10 PRECEDING AND 1 PRECEDING);
```

Rule definitions and results are explained in the guide "Swing trading strategy basics".
Backtest limits: every signal is taken (no 5-position cap), and the sector list is today's
Nifty 500 + Microcap 250, so some survivorship bias remains.
