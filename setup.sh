#!/usr/bin/env bash
# One-time setup. Run in Cloud Shell from inside this folder:   bash setup.sh
# Safe to run again: every step checks whether it is already done.
set -euo pipefail
cd "$(dirname "$0")"
say() { echo; echo "==> $*"; }
ok()  { echo "    OK: $*"; }

PROJECT="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
if [ -z "$PROJECT" ]; then
  echo "No Google Cloud project is selected. Run:  gcloud config set project YOUR_PROJECT_ID  then try again."
  exit 1
fi
SA="kite-pipeline@${PROJECT}.iam.gserviceaccount.com"

say "Step 1 of 6: Confirm your project"
echo "    Project: $PROJECT"
read -r -p "    Is this the right project? Type y and press Enter: " answer
[ "$answer" = "y" ] || { echo "Stopped. Select the right project with: gcloud config set project YOUR_PROJECT_ID"; exit 1; }

say "Step 2 of 6: Turn on the Google services we use (1 to 2 minutes)"
gcloud services enable bigquery.googleapis.com secretmanager.googleapis.com run.googleapis.com \
  cloudscheduler.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  iam.googleapis.com --project "$PROJECT"
ok "services are on"

say "Step 3 of 6: Kite API key (this is not a secret)"
if [ -f .env ] && grep -q '^KITE_API_KEY=[A-Za-z0-9]' .env; then
  ok ".env already has your API key"
else
  read -r -p "    Paste your Kite API key and press Enter: " KEY
  sed -e "s/^GCP_PROJECT=.*/GCP_PROJECT=${PROJECT}/" -e "s/^KITE_API_KEY=.*/KITE_API_KEY=${KEY}/" .env.example > .env
  ok "saved settings to .env"
fi

say "Step 4 of 6: Store your Kite API secret in Secret Manager"
if gcloud secrets describe kite-api-secret --project "$PROJECT" >/dev/null 2>&1; then
  ok "kite-api-secret already exists"
else
  read -r -s -p "    Paste your Kite API SECRET (it stays hidden as you paste) and press Enter: " KS; echo
  printf "%s" "$KS" | gcloud secrets create kite-api-secret --project "$PROJECT" \
    --replication-policy=automatic --data-file=- >/dev/null
  unset KS
  ok "kite-api-secret created"
fi
if ! gcloud secrets describe kite-access-token --project "$PROJECT" >/dev/null 2>&1; then
  gcloud secrets create kite-access-token --project "$PROJECT" --replication-policy=automatic >/dev/null
fi
ok "kite-access-token is ready (filled by ./kite login each day)"

say "Step 5 of 6: A service account (robot user) for the daily job"
if ! gcloud iam service-accounts describe "$SA" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam service-accounts create kite-pipeline --display-name="Kite pipeline" --project "$PROJECT"
  sleep 15  # give Google a moment to register the new account
fi
for ROLE in roles/bigquery.dataEditor roles/bigquery.jobUser roles/run.invoker roles/logging.logWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" --role="$ROLE" \
    --condition=None --quiet >/dev/null
done
gcloud secrets add-iam-policy-binding kite-access-token --project "$PROJECT" \
  --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor >/dev/null
# Lets Cloud Build package the code when you run deploy.sh
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${NUMBER}-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder --condition=None --quiet >/dev/null
ok "kite-pipeline service account has the access it needs"

say "Step 6 of 6: Python packages and BigQuery tables (2 to 3 minutes)"
python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
chmod +x kite
./kite setup

echo
echo "============================================================"
echo " SETUP COMPLETE. Next step:  ./kite login"
echo "============================================================"
