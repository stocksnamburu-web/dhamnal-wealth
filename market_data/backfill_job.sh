#!/usr/bin/env bash
# Runs the 4-year price backfill as a Cloud Run JOB (a batch task with no web
# request to keep open, so nothing hangs). Run only after approval:
#   bash market_data/backfill_job.sh
# Progress shows in the console (Cloud Run > Jobs > kite-backfill > Logs).
# Safe to run again: stocks already complete are skipped.
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; JOB="kite-backfill"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null

echo "=== 1/2 Building the backfill job (3 to 5 minutes) ==="
JOB_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --command python --args main.py,daily,--backfill
  --task-timeout 6h --max-retries 0 --memory 2Gi --cpu 1
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}" --clear-base-image 2>/dev/null || \
  gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}"

echo "=== 2/2 Starting it. It runs in Google Cloud; you can close this window. ==="
gcloud run jobs execute "${JOB}" --region "${REGION}"
echo
echo "To check how it is going:"
echo "  gcloud run jobs executions list --job ${JOB} --region ${REGION} --limit 1"
