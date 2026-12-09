#!/usr/bin/env bash
# Puts the daily job in the cloud and schedules it for 4:30 PM IST, Monday to Friday.
# Run in Cloud Shell from inside this folder:   bash deploy.sh
# Run it again any time you change the code, the stock list or .env.
set -euo pipefail
cd "$(dirname "$0")"
say() { echo; echo "==> $*"; }

[ -f .env ] || { echo "No .env file. Run: bash setup.sh"; exit 1; }
setting() { grep -E "^$1=" .env | tail -1 | cut -d= -f2-; }
PROJECT="$(setting GCP_PROJECT)"
REGION="$(setting BQ_LOCATION)"; REGION="${REGION:-asia-south1}"
SA="kite-pipeline@${PROJECT}.iam.gserviceaccount.com"
JOB=kite-daily

# Copy every setting from .env into a file Cloud Run understands (values can hold commas and spaces)
grep -E '^[A-Z_]+=' .env | grep -v '^TOKEN_STORE=' | \
  sed -E 's/^([A-Z_]+)=(.*)$/\1: "\2"/' > .env.cloud.yaml
echo 'TOKEN_STORE: "secret_manager"' >> .env.cloud.yaml

say "Step 1 of 2: Package the code and create the cloud job (5 to 10 minutes the first time)"
gcloud run jobs deploy "$JOB" --source . --region "$REGION" --project "$PROJECT" \
  --service-account "$SA" --task-timeout 3600 --max-retries 1 --memory 1Gi \
  --env-vars-file .env.cloud.yaml
rm -f .env.cloud.yaml

say "Step 2 of 2: Schedule it for 4:30 PM IST, Monday to Friday"
URI="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/${JOB}:run"
ACTION=create
gcloud scheduler jobs describe kite-daily-trigger --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 && ACTION=update
gcloud scheduler jobs "$ACTION" http kite-daily-trigger --location "$REGION" --project "$PROJECT" \
  --schedule "30 16 * * 1-5" --time-zone "Asia/Kolkata" --uri "$URI" --http-method POST \
  --oauth-service-account-email "$SA" >/dev/null

echo
echo "============================================================"
echo " DEPLOYED. The job '$JOB' runs at 4:30 PM IST on weekdays."
echo " Run it now:  gcloud run jobs execute $JOB --region $REGION --wait"
echo "============================================================"
