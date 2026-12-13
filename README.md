# dhamnal-wealth

Dhamnal Wealth stock research platform. Built one approved piece at a time.

## Piece 1: daily stock list (NSE + Kite)

Code: `stock_master/main.py`. Not deployed yet.

Each run:

1. Downloads NSE's equity list (`EQUITY_L.csv`), one row per ISIN, same rules as the existing `nse_data_download` code.
2. Downloads Kite's NSE instrument list. Each stock's **instrument token** comes from here, automatically.
   The Kite API key is read from Secret Manager (`kite-api-key`).
3. Matches them: NSE symbol = Kite trading symbol (EQ: same symbol; other series: `SYMBOL-SERIES`, e.g. `ABC-BE`).
4. Writes three tables in project `damnal-wealth`, dataset **`dw_nse_kite_first_download`** (Mumbai).
   Tables are created if missing and never dropped. All dates and times are IST.

| Table | Kept how | Columns |
|---|---|---|
| `stocks_nse_kite_download_master` | Latest download only (replaced each run) | DOWNLOAD_DATE, DOWNLOAD_TIMESTAMP, ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY, SERIES, DATE_OF_LISTING, PAID_UP_VALUE, MARKET_LOT, FACE_VALUE, SOURCE (BOTH / NSE_ONLY / KITE_ONLY), KITE_TRADINGSYMBOL, KITE_INSTRUMENT_TOKEN, KITE_EXCHANGE_TOKEN, KITE_NAME, KITE_TICK_SIZE, KITE_LOT_SIZE |
| `stocks_nse_kite_download_log` | Every download appended | Same as above + LOG_SYNC_DATE, LOG_SYNC_TIMESTAMP |
| `stocks_nse_kite_base_master` | One row per ISIN, forever | ISIN_NUMBER, SYMBOL, NAME_OF_COMPANY, SERIES, DATE_OF_LISTING, PAID_UP_VALUE, MARKET_LOT, FACE_VALUE, SYMBOL_CHANGED, SYMBOL_CHANGE_DATE, PREVIOUS_SYMBOL, COMPANY_NAME_CHANGED, COMPANY_NAME_CHANGE_DATE, PREVIOUS_COMPANY_NAME, KITE_TRADINGSYMBOL, KITE_INSTRUMENT_TOKEN, KITE_TOKEN_CHANGED, KITE_TOKEN_CHANGE_DATE, PREVIOUS_KITE_TOKEN, ON_KITE, LAST_SYNC_DATE, LAST_SYNC_TIMESTAMP |

Base master rules (same as `damnal_api_base_master`, plus the Kite token):

- New ISIN = new row. Kite-only rows (no ISIN) are not added.
- Symbol, company name or Kite token changed on the same ISIN: changed flag = yes, change date, previous value.
  Flags never reset.
- An ISIN missing from today's NSE file is kept as it was (its LAST_SYNC_DATE stops moving).
- A stock on NSE but not on Kite today: ON_KITE = no, last known Kite token kept.

Your existing tables in `damnal_wealth_live` are not touched.

## Files

- `stock_master/main.py`: the whole job, step by step, with comments
- `tests/`: checks on sample data (`python -m pytest -q`)
- `deploy.sh`: puts it in Google Cloud and schedules it (only after approval)

## Piece 2: Kite market data (separate job, not deployed)

Code: `market_data/` (its own `main.py`; does not touch piece 1). It only reads
`stocks_nse_kite_base_master` (rows with ON_KITE = yes). Dataset **`dw_kite_market_data`**, all IST.

| Table | Kept how |
|---|---|
| `stocks_daily_price_today` | Latest trading day only, rebuilt each run |
| `stocks_daily_price_master` | Append only. A (TRADE_DATE, ISIN_NUMBER) row is added only if not there; never updated or deleted |
| `stocks_intraday_snapshot_today` | Today's slots only (09:30, 12:00, 14:00, 15:15); cleared on a new day; re-running a slot replaces it |
| `stocks_intraday_snapshot_master` | Append only. A (TRADE_DATE, SNAPSHOT_SLOT, ISIN_NUMBER) row is added only if not there |

- Daily prices: normal run fetches the last 10 days and adds missing days. Backfill run (only when approved)
  starts each stock the day after its last stored date, or 2020-01-01.
- Splits and bonuses, handled like Zerodha (adjusted for splits and bonuses, not dividends):
  `stocks_daily_price_adjusted` (same columns) always matches Kite's adjusted history, and
  `stocks_corporate_action_log` records each split/bonus found. The master is never changed.
  New days go to both. If Kite's last 10 days for a stock differ from the adjusted table by more
  than 1%, that stock's full history is pulled again into the adjusted table only.
- Holidays: nothing runs on weekends or NSE trading holidays (`market_data/nse_holidays.csv`,
  from NSE's yearly circular; add the next year when NSE publishes it, usually in December).
  Snapshots also skip saving if most stocks haven't traded that day.
- Test mode: `python market_data/main.py daily --symbols TCS,RELIANCE,INFY --date 2026-12-08`
  and `python market_data/main.py snapshot --slot 09:30 --symbols TCS,RELIANCE,INFY`.
- Both need the day's Kite login: `python market_data/login.py` (secrets `kite-api-key`, `kite-api-secret`;
  saves `kite-access-token`).

## Piece 3: phone login page for Kite (separate service, not deployed)

Code: `kite_login/`. A small web page to bookmark on your phone. Each trading morning: open it, tap
**Log in with Zerodha**, sign in on Zerodha's page, and it shows **Logged in for today**. The day's Kite
access token is saved in Secret Manager (`kite-access-token`) for the market data jobs.

- Your password and app code stay with Zerodha; nothing here stores them.
- The token is never shown on screen or in logs.
- Only your Zerodha client ID (`ALLOWED_USER_ID`) is accepted; any other account's login is refused.
- `market_data/login.py` stays as a Cloud Shell backup.

One-time setup (after approval): secrets `kite-api-key` and `kite-api-secret`; deploy `kite_login/` as a
public Cloud Run service with `ALLOWED_USER_ID` set; put `https://<service address>/callback` as the
Redirect URL in the Kite developer console.

## Piece 4: NSE delivery data (separate job, built, not deployed)

Code: `nse_delivery/` (own `main.py`). Source: NSE's daily `sec_bhavdata_full_DDMMYYYY.csv` from NSE's archives.
Dataset `dw_kite_market_data`, IST. Reads the stock list base master only, for the ISIN.

| Table / view | Kept how |
|---|---|
| `stocks_daily_delivery_today` | Latest trading day only |
| `stocks_daily_delivery_master` | From 2020-01-01, append only by (TRADE_DATE, SYMBOL, SERIES) |
| `stocks_daily_full` (view) | Adjusted Kite prices + TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER, one row per stock per day |

Weekdays 8 PM IST with a 9 PM retry (in `deploy.sh`, not yet run). Backfill (`?backfill=yes` or `--backfill`)
goes slowly from 2020-01-01, skips days already stored and carries on if run again.

## Piece 5: Nivesh Desk, your private market website

Code: `nivesh_desk/` (own `main.py`, website in `nivesh_desk/web/`). A Moneycontrol/Tickertape-style site for you
only: ticker, markets page (indices, breadth, sectors, movers, volume shockers), sector heatmap, screener for every
NSE stock, stock pages with 2 years of candles, SMA/RSI/MACD and delivery %, compare, watchlist, holdings, to-dos
and notes. It only **reads** BigQuery; nothing here writes to your tables.

| Data | From |
|---|---|
| Daily prices, 2 years | `stocks_daily_price_adjusted` (re-read when the table changes, about 140 MB a time) |
| Delivery % | `stocks_daily_delivery_master` |
| Stock list, Kite symbols | `stocks_nse_kite_base_master` |
| Sectors, Nifty 50/500 membership | NSE's public index lists, refreshed daily |
| Live prices and index levels | Kite quotes every 15 seconds in market hours (needs the day's Kite login) |

- Private: one Cloud Run service, opened with a passcode (secret `portal-passcode`, kept 30 days per device).
- Without the day's Kite login it shows the latest closing prices and a "Log in to Kite" link.
- Holdings, to-dos, notes and watchlist are saved in your browser (My desk > Download backup to move them).
- Costs: scales to zero when unused; BigQuery reads stay well inside the free 1 TB a month.

Setup (once, in Cloud Shell): `git pull && bash nivesh_desk/deploy.sh`. It asks you to choose a passcode and prints
the website address. Run it again after updates. New passcode: `bash nivesh_desk/deploy.sh --new-passcode`.
Test locally on sample data: open `nivesh_desk/web/index.html` in a browser.
