#!/usr/bin/env bash
# Puts the phone login page in Google Cloud.
# Run in Cloud Shell, from the repo folder:  bash kite_login/deploy.sh AB1234
# (AB1234 = your Zerodha client ID; only that account's login is accepted.)
set -euo pipefail
ZERODHA_ID="${1:?Give your Zerodha client ID, e.g. bash kite_login/deploy.sh AB1234}"
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="kite-login"
SA="kite-login-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

echo "=== 1/3 Turning on services and creating the robot account ==="
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create kite-login-runner --display-name "Kite login page"
for S in kite-api-key kite-api-secret kite-access-token; do
  gcloud secrets add-iam-policy-binding "${S}" --member "serviceAccount:${SA}" \
    --role roles/secretmanager.secretAccessor >/dev/null
done
gcloud secrets add-iam-policy-binding kite-access-token --member "serviceAccount:${SA}" \
  --role roles/secretmanager.secretVersionManager >/dev/null
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

echo "=== 2/3 Building and deploying (3 to 5 minutes) ==="
gcloud run deploy "${SERVICE}" --source . --region "${REGION}" --service-account "${SA}" \
  --allow-unauthenticated --max-instances 1 --memory 512Mi \
  --set-env-vars "GCP_PROJECT=${PROJECT},ALLOWED_USER_ID=${ZERODHA_ID}"

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "=== 3/3 Done ==="
echo "Login page (bookmark this on your phone): ${URL}"
echo "Put this as the Redirect URL in developers.kite.trade:  ${URL}/callback"
