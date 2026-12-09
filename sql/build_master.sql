-- =====================================================================
-- Rebuilds the stock master and the change log from the full history of
-- NSE list snapshots + Kite instrument snapshots. Run every day; because it
-- replays all history each time, the result is always consistent and a
-- re-run can never double-count anything.
-- Parameter: @ended_after = download days a stock must be missing to be ENDED (5).
-- =====================================================================

CREATE TEMP TABLE days AS
SELECT download_date, ROW_NUMBER() OVER (ORDER BY download_date) AS dn
FROM (SELECT DISTINCT download_date FROM `{project}.{raw}.nse_equity_list_daily`);

CREATE TEMP TABLE snap AS
SELECT s.*, d.dn
FROM `{project}.{raw}.nse_equity_list_daily` s JOIN days d USING (download_date);

CREATE TEMP TABLE hist AS
SELECT isin, download_date, dn, symbol, company_name, series,
  LAG(dn)           OVER w AS prev_dn,
  LAG(symbol)       OVER w AS prev_symbol,
  LAG(company_name) OVER w AS prev_name,
  LAG(series)       OVER w AS prev_series
FROM snap
WINDOW w AS (PARTITION BY isin ORDER BY download_date);

-- ---------------------------------------------------------------- master
CREATE OR REPLACE TABLE `{project}.{core}.stock_master`
CLUSTER BY isin
OPTIONS (description = "One row per ISIN: NSE identity, your change flags, status and Kite match. Rebuilt daily.")
AS
WITH last_dn AS (SELECT MAX(dn) AS n FROM days),
cur AS (
  SELECT * FROM snap
  QUALIFY ROW_NUMBER() OVER (PARTITION BY isin ORDER BY download_date DESC) = 1
),
span AS (
  SELECT isin, MIN(download_date) AS first_seen, MAX(download_date) AS last_seen, MAX(dn) AS last_dn
  FROM snap GROUP BY isin
),
sym_chg AS (
  SELECT isin, ARRAY_AGG(STRUCT(download_date AS d, prev_symbol AS v) ORDER BY download_date DESC LIMIT 1)[OFFSET(0)] AS c
  FROM hist WHERE prev_symbol IS NOT NULL AND symbol != prev_symbol GROUP BY isin
),
name_chg AS (
  SELECT isin, ARRAY_AGG(STRUCT(download_date AS d, prev_name AS v) ORDER BY download_date DESC LIMIT 1)[OFFSET(0)] AS c
  FROM hist WHERE prev_name IS NOT NULL AND company_name != prev_name GROUP BY isin
),
kite AS (
  SELECT symbol AS kite_symbol,
         ARRAY_AGG(instrument_token ORDER BY snapshot_date DESC LIMIT 1)[OFFSET(0)] AS instrument_token,
         MIN(snapshot_date) AS kite_first_seen, MAX(snapshot_date) AS kite_last_seen
  FROM `{project}.{raw}.instruments_snapshot` WHERE segment = 'NSE'
  GROUP BY symbol
),
kite_latest AS (SELECT MAX(snapshot_date) AS d FROM `{project}.{raw}.instruments_snapshot`)
SELECT
  c.isin, c.symbol, c.company_name, c.series, c.listing_date, c.face_value, c.paid_up_value, c.market_lot,
  sc.c IS NOT NULL AS symbol_changed, sc.c.d AS symbol_change_date, sc.c.v AS previous_symbol,
  nc.c IS NOT NULL AS company_name_changed, nc.c.d AS company_name_change_date, nc.c.v AS previous_company_name,
  sp.first_seen, sp.last_seen,
  CASE
    WHEN sp.last_dn = (SELECT n FROM last_dn) THEN 'ACTIVE'
    WHEN (SELECT n FROM last_dn) - sp.last_dn < @ended_after THEN 'MISSING'
    ELSE 'ENDED'
  END AS status,
  -- Kite writes non-EQ series with a suffix, e.g. an NSE "BE" stock is SYMBOL-BE on Kite
  IF(c.series = 'EQ', c.symbol, CONCAT(c.symbol, '-', c.series)) AS kite_symbol,
  k.instrument_token,
  IFNULL(k.kite_last_seen = (SELECT d FROM kite_latest), FALSE) AS on_kite,
  k.kite_first_seen, k.kite_last_seen,
  CURRENT_TIMESTAMP() AS built_at
FROM cur c
JOIN span sp USING (isin)
LEFT JOIN sym_chg sc USING (isin)
LEFT JOIN name_chg nc USING (isin)
LEFT JOIN kite k ON k.kite_symbol = IF(c.series = 'EQ', c.symbol, CONCAT(c.symbol, '-', c.series));

-- ------------------------------------------------------------ change log
CREATE OR REPLACE TABLE `{project}.{core}.stock_change_log`
CLUSTER BY isin
OPTIONS (description = "Every new listing, symbol, name and series change, ended and returned stock. Rebuilt daily.")
AS
WITH first_day AS (SELECT MIN(download_date) AS d FROM days),
events AS (
  -- New listing (stocks already present on the very first download day are the starting list, not new)
  SELECT h.download_date AS event_date, h.isin, 'NEW_LISTING' AS event_type, CAST(NULL AS STRING) AS old_value,
         h.symbol AS new_value, h.symbol
  FROM hist h WHERE h.prev_dn IS NULL AND h.download_date > (SELECT d FROM first_day)
  UNION ALL
  SELECT download_date, isin, 'SYMBOL_CHANGE', prev_symbol, symbol, symbol
  FROM hist WHERE prev_symbol IS NOT NULL AND symbol != prev_symbol
  UNION ALL
  SELECT download_date, isin, 'NAME_CHANGE', prev_name, company_name, symbol
  FROM hist WHERE prev_name IS NOT NULL AND company_name != prev_name
  UNION ALL
  SELECT download_date, isin, 'SERIES_CHANGE', prev_series, series, symbol
  FROM hist WHERE prev_series IS NOT NULL AND series != prev_series
  UNION ALL
  -- Gone for @ended_after or more download days, then came back: ENDED + RETURNED
  SELECT d.download_date, h.isin, 'ENDED', h.prev_symbol, CAST(NULL AS STRING), h.prev_symbol
  FROM hist h JOIN days d ON d.dn = h.prev_dn + 1
  WHERE h.dn - h.prev_dn > @ended_after
  UNION ALL
  SELECT h.download_date, h.isin, 'RETURNED', CAST(NULL AS STRING), h.symbol, h.symbol
  FROM hist h WHERE h.dn - h.prev_dn > @ended_after
  UNION ALL
  -- Currently ended
  SELECT d.download_date, m.isin, 'ENDED', m.symbol, CAST(NULL AS STRING), m.symbol
  FROM `{project}.{core}.stock_master` m
  JOIN (SELECT isin, MAX(dn) AS last_dn FROM snap GROUP BY isin) x USING (isin)
  JOIN days d ON d.dn = x.last_dn + 1
  WHERE m.status = 'ENDED'
)
SELECT e.event_date, e.isin, e.event_type, e.old_value, e.new_value, e.symbol,
  -- An ISIN change is a new stock, but say so when the same symbol was on another ISIN shortly before
  IF(e.event_type = 'NEW_LISTING',
     (SELECT STRING_AGG(DISTINCT CONCAT('Same symbol was on ISIN ', o.isin), '; ')
        FROM hist o
       WHERE o.symbol = e.symbol AND o.isin != e.isin
         AND o.download_date BETWEEN DATE_SUB(e.event_date, INTERVAL 10 DAY) AND e.event_date),
     NULL) AS note
FROM events e;
