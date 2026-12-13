#!/usr/bin/env bash
# Puts Nivesh Desk (your private market website) on Google Cloud.
# Run in Cloud Shell, from the repo folder:
#   bash nivesh_desk/deploy.sh                                   put it up, or update it (passcode sign-in)
#   bash nivesh_desk/deploy.sh --google CLIENT_ID you@gmail.com  switch to Google sign-in, only that account
#   bash nivesh_desk/deploy.sh --new-passcode                    change the passcode
# Safe to run again: it updates the site and keeps your passcode and sign-in settings.
set -euo pipefail
MODE="${1:-}"
if [ "${MODE}" = "--google" ]; then
  GOOGLE_CLIENT_ID="${2:-}"; ALLOWED="${3:-}"
  case "${GOOGLE_CLIENT_ID}" in *.apps.googleusercontent.com) ;; *)
    echo "Usage: bash nivesh_desk/deploy.sh --google CLIENT_ID you@gmail.com"
    echo "The client ID ends in .apps.googleusercontent.com (see README: Google sign-in)."; exit 1;; esac
  case "${ALLOWED}" in *@*) ;; *) echo "Give the Google account that may sign in, e.g. you@gmail.com"; exit 1;; esac
fi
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
if [ "${MODE}" = "--new-passcode" ]; then
  read -r -s -p "New passcode (at least 8 characters): " CODE; echo
  [ "${#CODE}" -ge 8 ] || { echo "Too short."; exit 1; }
  printf '%s' "${CODE}" | gcloud secrets versions add portal-passcode --data-file=-
  unset CODE
fi
# Random key that signs the sign-in cookie (never typed by anyone).
gcloud secrets describe portal-session-key >/dev/null 2>&1 || \
  openssl rand -hex 32 | tr -d '\n' | gcloud secrets create portal-session-key --replication-policy automatic --data-file=-
for S in portal-passcode portal-session-key; do
  gcloud secrets add-iam-policy-binding "${S}" --member "serviceAccount:${SA}" \
    --role roles/secretmanager.secretAccessor >/dev/null
done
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
  --update-env-vars "^|^GCP_PROJECT=${PROJECT}|KITE_LOGIN_URL=${KITE_LOGIN_URL}${GOOGLE_CLIENT_ID:+|GOOGLE_CLIENT_ID=${GOOGLE_CLIENT_ID}|ALLOWED_EMAILS=${ALLOWED}}"

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "=== 4/4 Done ==="
SHORT_URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"
echo "Your website: ${SHORT_URL}"
echo "  (also reachable at ${URL})"
if [ -n "${GOOGLE_CLIENT_ID:-}" ] || gcloud run services describe "${SERVICE}" --region "${REGION}" --format=json | grep -q '"GOOGLE_CLIENT_ID"'; then
  echo "Sign-in: Google, only the allowed account(s). Passcode is off."
else
  echo "Sign-in: passcode. To switch to Google sign-in, follow README 'Google sign-in', using these two"
  echo "addresses as Authorized JavaScript origins:"
  echo "  ${SHORT_URL}"
  echo "  ${URL}"
fi
echo "The first open of the day takes about 30 seconds while it loads your data."
