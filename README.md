# Dhamnal Wealth: Kite → BigQuery data platform

The full step-by-step guide (what everything is, and how to set it up in Cloud Shell)
is the "Dhamnal Wealth data platform: setup guide" document. This file is the short version.

## Getting started in Cloud Shell

```bash
git clone https://github.com/stocksnamburu-web/dhamnal-wealth.git
cd dhamnal-wealth
bash setup.sh
```

The repo is private, so Cloud Shell asks for your GitHub username and a password.
For the password, paste a GitHub personal access token (GitHub → Settings →
Developer settings → Personal access tokens), not your GitHub password.

Later, to get the newest code: `cd ~/dhamnal-wealth && git pull`.

## Commands (run in Cloud Shell, inside this folder)

| Command | When | What it does |
|---|---|---|
| `bash setup.sh` | Once | Turns on Google services, stores your Kite secret, creates the robot account, installs Python packages, creates all BigQuery tables |
| `./kite login` | Every trading day | Kite login. Saves today's token to Secret Manager |
| `./kite check` | Any time | Is today's login still valid? |
| `./kite daily --limit 3` | First test | Runs the job for 3 stocks |
| `./kite daily` | Manual run | The full daily job (first run loads 4 years of history) |
| `./kite status` | Any time | Last 5 runs and data health |
| `bash deploy.sh` | Once, and after changes | Puts the job in the cloud, scheduled 4:30 PM IST Mon–Fri |

## BigQuery layout

| Dataset | Layer | Tables / views |
|---|---|---|
| `dw_raw` | Exactly what NSE and Kite sent (append-only) | nse_equity_list_daily, instruments_snapshot, universe_snapshot, daily_candles, quote_snapshot, holdings_snapshot, positions_snapshot, orders_daily, trades_daily |
| `dw_core` | Clean, trusted | **stock_master** (one row per ISIN, NSE + Kite), **stock_change_log**, dim_instrument, universe_membership, daily_ohlcv |
| `dw_analytics` | Views for analysis | v_stock_day_master, v_stock_coverage, v_coverage_history, v_daily_indicators, v_index_daily, v_stock_overview, v_recent_runs, v_instrument_changes, v_holdings_latest |
| `dw_ops` | How the pipeline is doing | coverage_daily, pipeline_runs, symbol_status (watermarks), symbol_load_history, error_log, adjustment_log |

## Code

- `pipeline/kite_fetch.py`: talks to Kite (rate limits, retries, 2000-day chunks)
- `pipeline/sync.py`: the daily job, step by step
- `pipeline/bq_store.py`: all BigQuery reads and writes
- `pipeline/portfolio.py`, `pipeline/universe.py`, `pipeline/credentials.py`, `pipeline/settings.py`
- `sql/`: every table and view, with comments
- `tests/`: `.venv/bin/python -m pip install pytest && .venv/bin/python -m pytest -q`
