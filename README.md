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

Code: `nivesh_desk/` (own `main.py`, website in `nivesh_desk/web/`). A private site for you only, built around
swing trading (2 to 20 day holds). It only **reads** BigQuery; nothing here writes to your tables.

- **Swing desk** (home page): market pulse (advancing/declining, % above 20 and 50-day averages, breakouts, new
  highs), sector strength over 1D/1W/1M, and today's setups: 20-day breakout on volume, 52-week high, volume
  spike, delivery spike, pullback in uptrend, leaders of strong sectors. Filter by sector and minimum value traded.
- **Stock page**: candles with 20/50-day averages and volume, a delivery % chart against its 20-day average, and
  swing levels (previous 20-day high/low, 52-week high, ATR, price − 2 ATR).
- Also: sector heatmap, screener for every NSE stock, markets page, compare, watchlist, holdings, to-dos, notes.

| Data | From |
|---|---|
| Daily prices, 2 years | `stocks_daily_price_adjusted` (re-read when the table changes, about 170 MB a time) |
| Delivery % | `stocks_daily_delivery_master` |
| Stock list, Kite symbols | `stocks_nse_kite_base_master` |
| Sectors | `stock_sector` (current rows, SECTOR level); NSE's index lists as a backup |
| Live prices and index levels | Kite quotes every 15 seconds in market hours (needs the day's Kite login) |

- Without the day's Kite login it shows the latest closing prices and a "Log in to Kite" link.
- Holdings, to-dos, notes and watchlist are saved in your browser (My desk > Download backup to move them).
- Costs: scales to zero when unused; BigQuery reads stay well inside the free 1 TB a month.

Setup (in Cloud Shell): `git pull && bash nivesh_desk/deploy.sh`. The first time it asks you to choose a passcode,
then prints the website address. Run it again after updates. New passcode: `bash nivesh_desk/deploy.sh --new-passcode`.

### Google sign-in (recommended)

Switches the site from the passcode to "Sign in with Google", open only to the Google account(s) you name.

1. Google Cloud console, project damnal-wealth: **Google Auth Platform > Branding** (or **APIs & Services > OAuth
   consent screen**). If asked, click Get started: app name `Nivesh Desk`, your email as support and contact email,
   Audience **External**. Leave it in **Testing**, and under **Audience > Test users** add your Gmail.
2. **Google Auth Platform > Clients > Create client**: type **Web application**, name `Nivesh Desk`. Under
   **Authorized JavaScript origins** add both website addresses that `deploy.sh` printed. No redirect URIs. Create,
   and copy the **Client ID** (ends in `.apps.googleusercontent.com`).
3. In Cloud Shell: `bash nivesh_desk/deploy.sh --google <CLIENT_ID> you@gmail.com`
   (several accounts: `a@gmail.com,b@gmail.com`).

Later runs of `deploy.sh` keep Google sign-in on. Signing out (footer link) needs a fresh Google sign-in.

Test locally on sample data: open `nivesh_desk/web/index.html` in a browser.

## Piece 6: 1-minute candles every 30 minutes (separate service, not deployed)

Code: `market_data/intraday.py`, deployed as its own Cloud Run service `kite-intraday-1min` (same code
folder as market data, so a 15 to 20 minute pull never holds up the 4 daily snapshots). Dataset
**`dw_kite_market_data`**, all IST, raw (unadjusted) prices, Kite's official candles.

| Table / view | Kept how |
|---|---|
| `stocks_intraday_1min_today` | Today's candles. Each pull (09:45, 10:15 ... 15:15, plus a last full-day pull at 15:45) replaces each stock's rows for today with candles from 09:15 to the last finished minute. The day stays here overnight |
| `stocks_intraday_1min_master` | Append only. Today's data is never written here: each day is appended the NEXT morning at 09:00 (and the one-off backfill fills past days). Key TRADE_DATE + CANDLE_TIME + ISIN_NUMBER. Partitioned by day; days older than 1 year drop off automatically |
| `stocks_intraday_1min_all` (view) | Master plus today, in one place |
| `stocks_intraday_2min`, `stocks_intraday_5min` (views) | Built from the 1-minute data, buckets counted from 09:15 |

Columns: TRADE_DATE, CANDLE_TIME, ISIN_NUMBER, SYMBOL, KITE_INSTRUMENT_TOKEN, OPEN, HIGH, LOW, CLOSE,
VOLUME, CANDLE_SOURCE, LOAD_TIMESTAMP.

Next-morning move (09:00 IST weekdays, no Kite login needed): checks each PAST day in the today table
(times 09:15 to 15:29, no empty/zero/negative prices, high not below low, volume not negative, at least
half the stock list present). Only if they pass is that day added to the master and cleared from the today
table, in one transaction. If a check fails, the day stays in the today table (still visible in the views)
and the scheduler shows the run as failed; re-running is safe. Friday's data moves on Monday morning.

Kite limits: 3 candle calls a second, so one pull of all ~2,650 stocks takes about 15 minutes.

- Deploy and switch on schedules: `bash market_data/intraday_deploy.sh`
- One-off 1-year backfill (Cloud Run job, outside market hours, about 2 to 3 hours):
  `bash market_data/intraday_backfill_job.sh 365` (it first checks Kite has minute data that far back)
- Test: `python market_data/intraday.py pull --symbols TCS,RELIANCE,INFY`

## Piece 7: sector for every stock (separate monthly job, not deployed)

Code: `stock_sector/main.py`, a Cloud Run job `stock-sector`, run on the 1st of each month at 07:00 IST.
NSE's own per-stock page blocks Google Cloud (403 on the first run), so the sources are:

1. **BSE, all 4 levels** (BSE and NSE use the same classification): BSE's scrip list maps each ISIN to its
   BSE code, then one call per company, about 1 a second (about 45 minutes). If BSE refuses 5 times in a row
   it is skipped for that run, and the job says so.
2. **NSE index list files** (Nifty 500, Microcap 250, Total Market) from NSE's archives, like the bhavcopy:
   the SECTOR level only, about 750 bigger stocks; used only where BSE gave nothing, never replacing a BSE row.
3. Anything left is UNCLASSIFIED in the views.

Table `dw_kite_market_data.stock_sector`, one row per ISIN per period, never deleted: ISIN_NUMBER, SYMBOL,
NAME_OF_COMPANY, MACRO_SECTOR, SECTOR, INDUSTRY, BASIC_INDUSTRY, VALID_FROM, VALID_TO (empty = current),
IS_CURRENT, SOURCE, LOAD_TIMESTAMP.

- A stock's first classification is valid from 1900-01-01, so all its history gets a sector.
- If NSE reclassifies a stock, the old row is closed the day before and a new row starts.
- Stocks no source classifies, or that fail, keep their last known row. If fewer than 1 in 5 come back,
  nothing is saved.
- Manual fallback: on your own computer `python3 nse_sector_to_csv.py` writes `sectors.csv` from NSE; upload it
  to Cloud Shell and run `python3 stock_sector/main.py load-file ~/sectors.csv`.

Views with the 4 sector columns added (sector that applied on each row's date; no sector = UNCLASSIFIED):
`stocks_daily_price_with_sector`, `stocks_daily_price_adjusted_with_sector`,
`stocks_daily_delivery_with_sector`, `stocks_daily_full_with_sector`,
`stocks_intraday_snapshot_with_sector`, `stocks_intraday_1min_with_sector`,
`stocks_intraday_2min_with_sector`, `stocks_intraday_5min_with_sector`.
A view is made only once its source table exists; each run checks again. To remake them at any time:
`gcloud run jobs execute stock-sector --region asia-south1 --args=views`.

- Deploy, schedule and first run: `bash stock_sector/deploy.sh`
- Test: `python stock_sector/main.py refresh --symbols TCS,RELIANCE,INFY`
