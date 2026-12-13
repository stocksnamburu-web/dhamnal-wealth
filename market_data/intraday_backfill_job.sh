#!/usr/bin/env bash
# One-off fill of the 1-minute master for past days, as a Cloud Run JOB.
# Default 365 days (1 year); give a smaller number for less:
#   bash market_data/intraday_backfill_job.sh        (last year)
#   bash market_data/intraday_backfill_job.sh 30     (last 30 days)
# It first checks that Kite serves minute data that far back, and refuses to
# run during market hours. Safe to run again: nothing is added twice.
# Progress: Cloud Run > Jobs > kite-intraday-backfill > Logs.
set -euo pipefail
DAYS="${1:-365}"
PROJECT="damnal-wealth"; REGION="asia-south1"; JOB="kite-intraday-backfill"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null

echo "=== 1/2 Building the backfill job for ${DAYS} days (3 to 5 minutes) ==="
JOB_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --command python --args "intraday.py,backfill,--days,${DAYS}"
  --task-timeout 8h --max-retries 0 --memory 2Gi --cpu 1
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}" --clear-base-image || \
  gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}"

echo "=== 2/2 Starting it. It runs in Google Cloud; you can close this window. ==="
gcloud run jobs execute "${JOB}" --region "${REGION}"
echo
echo "To check how it is going:"
echo "  gcloud run jobs executions list --job ${JOB} --region ${REGION} --limit 1"
