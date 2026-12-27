#!/usr/bin/env bash
# Switches on the evening catch-up runs (India time, EVERY day, weekends too),
# so days missed without a Kite login fill themselves once you log in.
#   19:00 and 22:00  daily prices     (kite-market-data  /catchup)
#   19:45 and 22:45  1-minute candles (kite-intraday-1min /catchup)
# The two kinds are 45 minutes apart so they never share Kite's rate limit.
# Each run first checks BigQuery for missing trading days; when nothing is
# missing it stops at once, without calling Kite. With no valid login it just
# says so, and the next run tries again.
# Run once, after deploying both services with this code:
#   bash market_data/catchup_schedule.sh
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
gcloud config set project "${PROJECT}" >/dev/null
url() { gcloud run services describe "$1" --region "${REGION}" --format='value(status.url)'; }
DAILY_URL="$(url kite-market-data)"
MIN_URL="$(url kite-intraday-1min)"

job() {  # job NAME CRON BASE_URL
  local A=create
  gcloud scheduler jobs describe "$1" --location "${REGION}" >/dev/null 2>&1 && A=update
  gcloud scheduler jobs "${A}" http "$1" --location "${REGION}" --schedule "$2" \
    --time-zone "Asia/Kolkata" --uri "$3/catchup" --http-method GET \
    --oidc-service-account-email "${SA}" --oidc-token-audience "$3" --attempt-deadline 1800s
}
job catchup-daily-prices "0 19,22 * * *"  "${DAILY_URL}"
job catchup-1min         "45 19,22 * * *" "${MIN_URL}"
echo "Catch-up schedules are on: 19:00/22:00 daily prices, 19:45/22:45 1-minute candles."
