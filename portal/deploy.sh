#!/usr/bin/env bash
# Puts Dhamnal Wealth (your private market website) on Google Cloud.
# Run in Cloud Shell, from the repo folder:  bash portal/deploy.sh
# First time: bash portal/deploy.sh --google YOUR_CLIENT_ID   (see README, Piece 5)
# Safe to run again: it updates the site and remembers your sign-in settings.
set -euo pipefail
PROJECT="damnal-wealth"; REGION="asia-south1"; SERVICE="dhamnal-wealth-portal"
SA="portal-runner@${PROJECT}.iam.gserviceaccount.com"
cd "$(dirname "$0")"
gcloud config set project "${PROJECT}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')"

echo "=== 1/4 Turning on services and creating the robot account ==="
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com bigquery.googleapis.com bigquerystorage.googleapis.com
gcloud iam service-accounts describe "${SA}" >/dev/null 2>&1 || \
  gcloud iam service-accounts create portal-runner --display-name "Dhamnal Wealth website (read only)"
# Read BigQuery only. It can run queries and read tables, never change them.
for ROLE in roles/bigquery.jobUser roles/bigquery.dataViewer roles/bigquery.readSessionUser; do
  gcloud projects add-iam-policy-binding "${PROJECT}" --member "serviceAccount:${SA}" \
    --role "${ROLE}" --condition=None >/dev/null
done
gcloud projects add-iam-policy-binding "${PROJECT}" \
  --member "serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role roles/run.builder --condition=None >/dev/null

echo "=== 2/4 Google sign-in and Kite access ==="
# Usage: bash portal/deploy.sh --google YOUR_CLIENT_ID   (first time; later runs remember it)
if [ "${1:-}" = "--google" ] && [ -n "${2:-}" ]; then
  if gcloud secrets describe portal-google-client-id >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add portal-google-client-id --data-file=-
  else
    printf '%s' "$2" | gcloud secrets create portal-google-client-id --replication-policy automatic --data-file=-
  fi
fi
CLIENT_ID="$(gcloud secrets versions access latest --secret portal-google-client-id 2>/dev/null || true)"
if [ -z "${CLIENT_ID}" ]; then
  echo
  echo "Google sign-in needs a Client ID first. Follow the steps in the README (Piece 5), then run:"
  echo "  bash portal/deploy.sh --google YOUR_CLIENT_ID"
  exit 1
fi
# Only the Google account you are signed in with here (Cloud Shell) can open the site.
ALLOWED="$(gcloud config get-value account 2>/dev/null)"
echo "Only ${ALLOWED} will be able to sign in."
if ! gcloud secrets describe portal-session-key >/dev/null 2>&1; then
  head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' | gcloud secrets create portal-session-key --replication-policy automatic --data-file=-
fi
gcloud secrets add-iam-policy-binding portal-session-key --member "serviceAccount:${SA}" \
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
ENV_FILE="$(mktemp)"
trap 'rm -f "${ENV_FILE}"' EXIT
cat > "${ENV_FILE}" <<ENVEOF
GCP_PROJECT: "${PROJECT}"
KITE_LOGIN_URL: "${KITE_LOGIN_URL}"
GOOGLE_CLIENT_ID: "${CLIENT_ID}"
ALLOWED_EMAILS: "${ALLOWED}"
ENVEOF
gcloud run deploy "${SERVICE}" --source . --region "${REGION}" --service-account "${SA}" \
  --allow-unauthenticated --min-instances 0 --max-instances 1 --memory 1Gi --cpu 1 --timeout 300 \
  --env-vars-file "${ENV_FILE}"

URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"
echo
echo "=== 4/4 Removing the old nivesh-desk setup, if it is there ==="
gcloud run services delete nivesh-desk --region "${REGION}" --quiet >/dev/null 2>&1 && echo "Removed old service nivesh-desk." || true
gcloud iam service-accounts delete "nivesh-desk-runner@${PROJECT}.iam.gserviceaccount.com" --quiet >/dev/null 2>&1 && echo "Removed old robot account nivesh-desk-runner." || true
gcloud secrets delete portal-passcode --quiet >/dev/null 2>&1 && echo "Removed the old passcode." || true
echo
echo "=== Done ==="
echo "Your website: ${URL}"
echo "Open it, tap Sign in with Google, and bookmark it. The first open of the day takes about 30 seconds while it loads your data."
