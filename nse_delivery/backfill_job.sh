#!/usr/bin/env bash
# One-time load of NSE delivery data from 2020-01-01, as a Cloud Run JOB
# (a batch task; nothing waits on a web connection). Run after deploy.sh:
#   bash nse_delivery/backfill_job.sh
# It goes slowly (about 2 seconds a day), so expect around 2 hours.
# Safe to run again: days already stored are skipped.
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; JOB="nse-delivery-backfill"
SA="nse-delivery-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null

echo "=== 1/2 Building the backfill job (3 to 5 minutes) ==="
JOB_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --command python --args main.py,--backfill
  --task-timeout 8h --max-retries 0 --memory 1Gi --cpu 1
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}" --clear-base-image || \
  gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}"

echo "=== 2/2 Starting it. It runs in Google Cloud; you can close this window. ==="
gcloud run jobs execute "${JOB}" --region "${REGION}"
echo
echo "To check how it is going:"
echo "  gcloud run jobs executions list --job ${JOB} --region ${REGION} --limit 1"
