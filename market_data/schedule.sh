#!/usr/bin/env bash
# Switches on the market data schedules (India time, Monday to Friday).
# Run only after approval:  bash market_data/schedule.sh
#   Intraday snapshots: 09:30, 12:00, 14:00, 15:15
#   Daily prices:       17:00 (after the 4 PM cut-off; re-checks the last 10 days)
# Weekends and NSE holidays are skipped by the job itself.
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="kite-market-data"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
gcloud config set project "${PROJECT}" >/dev/null
gcloud services enable cloudscheduler.googleapis.com
URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"

job() {  # job NAME CRON PATH DEADLINE
  local A=create
  gcloud scheduler jobs describe "$1" --location "${REGION}" >/dev/null 2>&1 && A=update
  gcloud scheduler jobs "${A}" http "$1" --location "${REGION}" --schedule "$2" \
    --time-zone "Asia/Kolkata" --uri "${URL}$3" --http-method GET \
    --oidc-service-account-email "${SA}" --oidc-token-audience "${URL}" --attempt-deadline "$4"
}
job snapshot-0930 "30 9 * * 1-5"  "/snapshot?slot=09:30" 300s
job snapshot-1200 "0 12 * * 1-5"  "/snapshot?slot=12:00" 300s
job snapshot-1400 "0 14 * * 1-5"  "/snapshot?slot=14:00" 300s
job snapshot-1515 "15 15 * * 1-5" "/snapshot?slot=15:15" 300s
job daily-prices  "0 17 * * 1-5"  "/daily"               1800s
echo "Schedules are on."
