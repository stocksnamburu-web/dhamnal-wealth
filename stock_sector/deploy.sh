#!/usr/bin/env bash
# Puts the monthly sector job in Google Cloud, schedules it for the 1st of each
# month at 07:00 IST, and runs it once now (about 45 minutes, in the background).
# Run in Cloud Shell, from the repo folder:  bash stock_sector/deploy.sh
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; JOB="stock-sector"
SA="stock-sector-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

echo "=== 1/4 Turning on services and creating the robot account ==="
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  cloudscheduler.googleapis.com bigquery.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create stock-sector-runner --display-name "NSE sector job"
for ROLE in roles/bigquery.dataEditor roles/bigquery.jobUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

echo "=== 2/4 Building the job (3 to 5 minutes) ==="
JOB_ARGS=(--source . --region "${REGION}" --service-account "${SA}"
  --task-timeout 2h --max-retries 0 --memory 512Mi --cpu 1
  --set-env-vars "GCP_PROJECT=${PROJECT},BQ_LOCATION=${REGION}")
gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}" --clear-base-image || \
  gcloud run jobs deploy "${JOB}" "${JOB_ARGS[@]}"
gcloud run jobs add-iam-policy-binding "${JOB}" --region "${REGION}" \
  --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null

echo "=== 3/4 Monthly schedule: 1st of each month, 07:00 IST ==="
RUN_URL="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/${JOB}:run"
A=create
gcloud scheduler jobs describe stock-sector-monthly --location "${REGION}" >/dev/null 2>&1 && A=update
gcloud scheduler jobs "${A}" http stock-sector-monthly --location "${REGION}" \
  --schedule "0 7 1 * *" --time-zone "Asia/Kolkata" --uri "${RUN_URL}" --http-method POST \
  --oauth-service-account-email "${SA}"

echo "=== 4/4 First run now (runs in Google Cloud; you can close this window) ==="
gcloud run jobs execute "${JOB}" --region "${REGION}"
echo
echo "To check how it is going:"
echo "  gcloud run jobs executions list --job ${JOB} --region ${REGION} --limit 1"
