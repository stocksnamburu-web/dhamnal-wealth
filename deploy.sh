#!/usr/bin/env bash
# Puts the daily NSE + Kite stock list job in Google Cloud and schedules it.
# Not approved to run yet: the schedule time below is a placeholder.
# Run in Cloud Shell, inside this folder:  bash deploy.sh
# Safe to run again after code changes: it updates what already exists.
set -euo pipefail

PROJECT="damnal-wealth"
REGION="asia-south1"
SERVICE="stock-list"
SA_NAME="stock-list-runner"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
SCHEDULE="0 9 * * 1-5"   # 9:00 AM IST, Monday to Friday (Kite refreshes its list around 8:30 AM)

step() { echo; echo "=== $* ==="; }

step "1/5 Using project ${PROJECT}"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

step "2/5 Turning on the Google services we need"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com bigquery.googleapis.com secretmanager.googleapis.com

step "3/5 Creating the robot account ${SA_NAME} (skipped if it exists)"
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "${SA_NAME}" --display-name "Daily NSE + Kite stock list"
# Read the Kite API key (and daily login token, when present) from Secret Manager.
for SECRET in kite-api-key kite-access-token; do
  if gcloud secrets describe "${SECRET}" >/dev/null 2>&1; then
    gcloud secrets add-iam-policy-binding "${SECRET}" \
      --member "serviceAccount:${SA}" --role roles/secretmanager.secretAccessor >/dev/null
  else
    echo "Note: secret ${SECRET} not found yet; skipping."
  fi
done
for ROLE in roles/bigquery.dataEditor roles/bigquery.jobUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
# Lets Cloud Build build the code from this folder.
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

step "4/5 Building and deploying the service ${SERVICE} (takes 3 to 5 minutes)"
gcloud run deploy "${SERVICE}" --source . --region "${REGION}" \
  --service-account "${SA}" --no-allow-unauthenticated \
  --memory 1Gi --timeout 600 --max-instances 1 \
  --set-env-vars "GCP_PROJECT=${PROJECT},DATASET_ID=dw_nse_kite_first_download,BQ_LOCATION=${REGION}"
gcloud run services add-iam-policy-binding "${SERVICE}" --region "${REGION}" \
  --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null
URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"

step "5/5 Scheduling it: ${SCHEDULE} (India time)"
if gcloud scheduler jobs describe stock-list-daily --location "${REGION}" >/dev/null 2>&1; then
  ACTION=update
else
  ACTION=create
fi
gcloud scheduler jobs "${ACTION}" http stock-list-daily --location "${REGION}" \
  --schedule "${SCHEDULE}" --time-zone "Asia/Kolkata" --uri "${URL}/" --http-method GET \
  --oidc-service-account-email "${SA}" --oidc-token-audience "${URL}" \
  --attempt-deadline 600s

echo
echo "Done. To run it once right now:"
echo "  gcloud scheduler jobs run stock-list-daily --location ${REGION}"
