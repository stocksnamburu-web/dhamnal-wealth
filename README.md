# dhamnal-wealth

Dhamnal Wealth stock research platform. Built one approved piece at a time.

## Piece 1: daily stock list (NSE + Kite)

Every weekday at 9:00 AM India time, the service `stock-list`:

1. Downloads NSE's equity list (`EQUITY_L.csv`) and keeps one row per ISIN, exactly as your old code did.
2. Downloads Kite's NSE instrument list. This is where each stock's **instrument token** comes from, fetched
   automatically every run. It does **not** need your daily Kite login.
3. Matches the two: NSE symbol = Kite trading symbol (EQ series: same symbol; other series: `SYMBOL-SERIES`, e.g. `ABC-BE`).
4. Saves to BigQuery dataset **`dw_master`** (Mumbai region):

| Table | What it holds |
|---|---|
| `stocks_daily_base` | Only the latest run. Replaced each run |
| `stocks_daily_log` | Every run, added on. Never deleted |

Both tables have the same columns. The log has one more: `LOG_SYNC_TIMESTAMP`.

- `RUN_DATE`, `RUN_NUMBER`, `RUN_TIMESTAMP`: all IST. A second run on the same day is run 2, and so on.
- `SOURCE`: `BOTH`, `NSE_ONLY` (NSE lists it, Kite doesn't), or `KITE_ONLY` (Kite lists it, NSE's equity list doesn't, e.g. ETFs).
- NSE columns: `ISIN_NUMBER`, `SYMBOL`, `NAME_OF_COMPANY`, `SERIES`, `DATE_OF_LISTING`, `PAID_UP_VALUE`, `MARKET_LOT`, `FACE_VALUE`.
- Kite columns: `KITE_TRADINGSYMBOL`, `KITE_INSTRUMENT_TOKEN`, `KITE_EXCHANGE_TOKEN`, `KITE_NAME`, `KITE_TICK_SIZE`, `KITE_LOT_SIZE`.

Your existing tables in `damnal_wealth_live` are not touched.

## Putting it in Google Cloud (once, in Cloud Shell)

```bash
gh auth login                                   # only the first time: sign in to GitHub
gh repo clone stocksnamburu-web/dhamnal-wealth  # only the first time
cd ~/dhamnal-wealth && git pull                 # get the latest code
bash deploy.sh                                  # build, deploy and schedule
gcloud scheduler jobs run stock-list-daily --location asia-south1   # run once now
```

## Files

- `stock_master/main.py`: the whole job, step by step, with comments
- `tests/`: checks on sample data (`python -m pytest -q`)
- `deploy.sh`: puts it in Google Cloud and schedules it
