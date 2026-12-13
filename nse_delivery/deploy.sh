#!/usr/bin/env bash
# Puts the NSE delivery job in Google Cloud and schedules it weekdays 8 PM and 9 PM IST.
# The one-time history load from 2020 is separate: bash nse_delivery/backfill_job.sh
# Run in Cloud Shell, from the repo folder:  bash nse_delivery/deploy.sh
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="nse-delivery"
SA="nse-delivery-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  cloudscheduler.googleapis.com bigquery.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create nse-delivery-runner --display-name "NSE delivery data"
for ROLE in roles/bigquery.dataEditor roles/bigquery.jobUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

DEPLOY_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --no-allow-unauthenticated --max-instances 1 --memory 1Gi --timeout 3600
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}" --clear-base-image || \
  gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}"
gcloud run services add-iam-policy-binding "${SERVICE}" --region "${REGION}" \
  --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null
URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"

for J in "nse-delivery-8pm|0 20 * * 1-5" "nse-delivery-9pm|0 21 * * 1-5"; do
  NAME="${J%%|*}"; CRON="${J#*|}"
  if gcloud scheduler jobs describe "${NAME}" --location "${REGION}" >/dev/null 2>&1; then A=update; else A=create; fi
  gcloud scheduler jobs "${A}" http "${NAME}" --location "${REGION}" --schedule "${CRON}" \
    --time-zone "Asia/Kolkata" --uri "${URL}/" --http-method GET \
    --oidc-service-account-email "${SA}" --oidc-token-audience "${URL}" --attempt-deadline 1800s
done
echo "Done. Service: ${URL}"
