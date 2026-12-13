#!/usr/bin/env bash
# Puts Nivesh Desk (your private market website) on Google Cloud.
# Run in Cloud Shell, from the repo folder:  bash nivesh_desk/deploy.sh
# Safe to run again: it updates the site and keeps your passcode.
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="nivesh-desk"
SA="nivesh-desk-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

echo "=== 1/4 Turning on services and creating the robot account ==="
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com bigquery.googleapis.com bigquerystorage.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create nivesh-desk-runner --display-name "Nivesh Desk website (read only)"
# Read BigQuery only. It can run queries and read tables, never change them.
for ROLE in roles/bigquery.jobUser roles/bigquery.dataViewer roles/bigquery.readSessionUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

echo "=== 2/4 Passcode and Kite access ==="
if ! gcloud secrets describe portal-passcode >/dev/null 2>&1; then
  while true; do
    read -r -s -p "Choose a passcode for the website (at least 8 characters): " CODE; echo
    [ "${#CODE}" -ge 8 ] && break
    echo "Too short, try again."
  done
  printf '%s' "${CODE}" | gcloud secrets create portal-passcode --replication-policy automatic --data-file=-
  unset CODE
else
  echo "Passcode already set (to change it: bash nivesh_desk/deploy.sh --new-passcode)."
fi
if [ "${1:-}" = "--new-passcode" ]; then
  read -r -s -p "New passcode (at least 8 characters): " CODE; echo
  [ "${#CODE}" -ge 8 ] || { echo "Too short."; exit 1; }
  printf '%s' "${CODE}" | gcloud secrets versions add portal-passcode --data-file=-
  unset CODE
fi
gcloud secrets add-iam-policy-binding portal-passcode --member "serviceAccount:${SA}" \
  --role roles/secretmanager.secretAccessor >/dev/null
for S in kite-api-key kite-access-token; do
  if gcloud secrets describe "${S}" >/dev/null 2>&1; then
    gcloud secrets add-iam-policy-binding "${S}" --member "serviceAccount:${SA}" \
      --role roles/secretmanager.secretAccessor >/dev/null
  else
    echo "Note: secret ${S} is not there yet, so live prices stay off until the Kite login is set up."
  fi
done
KITE_LOGIN_URL="$(gcloud run services describe kite-login --region "${REGION}" --format='value(status.url)' 2>/dev/null || true)"

echo "=== 3/4 Building and deploying (3 to 5 minutes) ==="
gcloud run deploy "${SERVICE}" --source . --region "${REGION}" --service-account "${SA}" \
  --allow-unauthenticated --min-instances 0 --max-instances 1 --memory 1Gi --cpu 1 --timeout 300 \
  --set-env-vars "GCP_PROJECT=${PROJECT},KITE_LOGIN_URL=${KITE_LOGIN_URL}"

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "=== 4/4 Done ==="
echo "Your website: ${URL}"
echo "Open it, type your passcode, and bookmark it. The first open of the day takes about 30 seconds while it loads your data."
