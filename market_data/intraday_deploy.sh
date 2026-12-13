#!/usr/bin/env bash
# Puts the 1-minute candle service in Google Cloud and switches on its schedules
# (India time, Monday to Friday; weekends and NSE holidays are skipped by the job).
#   Pulls of today's candles: 09:45, 10:15, 10:45 ... 15:15 (every 30 minutes),
#                             plus a last full-day pull at 15:45 after the close
#   Next-morning move (check yesterday, then append it to the master): 09:00
# It is its own service (kite-intraday-1min), so a 15 to 20 minute pull never
# holds up the 4 daily snapshots. Uses the same robot account as market data.
# Run in Cloud Shell, from the repo folder, after market_data/deploy.sh has been
# run once:   bash market_data/intraday_deploy.sh
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="kite-intraday-1min"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com

echo "=== 1/3 Building and deploying (3 to 5 minutes) ==="
DEPLOY_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --no-allow-unauthenticated --max-instances 1 --concurrency 1 --memory 1Gi --cpu 1 --timeout 3600
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION},APP_MODULE=intraday")
gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}" --clear-base-image || \
  gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}"
gcloud run services add-iam-policy-binding "${SERVICE}" --region "${REGION}" \
  --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null
URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"

echo "=== 2/3 Schedules ==="
job() {  # job NAME CRON PATH
  local A=create
  gcloud scheduler jobs describe "$1" --location "${REGION}" >/dev/null 2>&1 && A=update
  gcloud scheduler jobs "${A}" http "$1" --location "${REGION}" --schedule "$2" \
    --time-zone "Asia/Kolkata" --uri "${URL}$3" --http-method GET \
    --oidc-service-account-email "${SA}" --oidc-token-audience "${URL}" --attempt-deadline 1800s
}
job intraday-1min-pull-0945 "45 9 * * 1-5"        "/pull"
job intraday-1min-pull      "15,45 10-14 * * 1-5" "/pull"
job intraday-1min-pull-15   "15,45 15 * * 1-5"    "/pull"
job intraday-1min-move      "0 9 * * 1-5"         "/move"

echo
echo "=== 3/3 Done. Service: ${URL} ==="
echo "Test with 3 stocks (during market hours):"
echo "  curl -sS -H \"Authorization: Bearer \$(gcloud auth print-identity-token)\" \"${URL}/pull?symbols=TCS,RELIANCE,INFY\""
echo "After the first pull has created the tables, add the sector views for them:"
echo "  gcloud run jobs execute stock-sector --region ${REGION} --args=views"
