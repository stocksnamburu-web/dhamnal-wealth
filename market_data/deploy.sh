#!/usr/bin/env bash
# Puts the market data jobs (daily prices, intraday snapshots) in Google Cloud.
# No schedules are created here; they are switched on later, after the tests.
# Run in Cloud Shell, from the repo folder:  bash market_data/deploy.sh
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="kite-market-data"
SA="market-data-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

echo "=== 1/3 Turning on services and creating the robot account ==="
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com bigquery.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create market-data-runner --display-name "Kite market data jobs"
for ROLE in roles/bigquery.dataEditor roles/bigquery.jobUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
for S in kite-api-key kite-access-token; do
  gcloud secrets add-iam-policy-binding "${S}" --member "serviceAccount:${SA}" \
    --role roles/secretmanager.secretAccessor >/dev/null
done
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

echo "=== 2/3 Building and deploying (3 to 5 minutes) ==="
DEPLOY_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --no-allow-unauthenticated --max-instances 1 --memory 2Gi --cpu 1 --timeout 3600
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
# Built from the Dockerfile; --clear-base-image drops the earlier buildpack setting.
gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}" --clear-base-image || \
  gcloud run deploy "${SERVICE}" "${DEPLOY_ARGS[@]}"
gcloud run services add-iam-policy-binding "${SERVICE}" --region "${REGION}" \
  --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "=== 3/3 Done. Service: ${URL} ==="
echo "Test with 3 stocks for one day:"
echo "  curl -sS -H \"Authorization: Bearer \$(gcloud auth print-identity-token)\" \"${URL}/daily?symbols=TCS,RELIANCE,INFY&days=0\""
