#!/usr/bin/env bash
# One-time: let GitHub deploy this code to Google Cloud by itself, with no stored keys.
# Run in Cloud Shell from inside this folder, AFTER setup.sh:
#     bash github_setup.sh YOUR_GITHUB_USERNAME/YOUR_REPO_NAME
# Safe to run again.
set -euo pipefail
cd "$(dirname "$0")"
say() { echo; echo "==> $*"; }
ok()  { echo "    OK: $*"; }

REPO="${1:-}"
[[ "$REPO" == */* ]] || { echo "Usage: bash github_setup.sh OWNER/REPO   (e.g. pradeep/dhamnal-wealth)"; exit 1; }
PROJECT="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION=asia-south1
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
DEPLOYER="github-deployer@${PROJECT}.iam.gserviceaccount.com"
RUNNER="kite-pipeline@${PROJECT}.iam.gserviceaccount.com"
POOL=github
PROVIDER=github-repo

say "Step 1 of 4: Services and image storage"
gcloud services enable iamcredentials.googleapis.com sts.googleapis.com artifactregistry.googleapis.com \
  run.googleapis.com cloudscheduler.googleapis.com --project "$PROJECT"
gcloud artifacts repositories describe pipeline --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 || \
  gcloud artifacts repositories create pipeline --repository-format=docker --location "$REGION" \
    --project "$PROJECT" --description "Docker images for the data pipeline"
ok "Artifact Registry 'pipeline' is ready"

say "Step 2 of 4: A deploy-only robot account for GitHub"
gcloud iam service-accounts describe "$DEPLOYER" --project "$PROJECT" >/dev/null 2>&1 || {
  gcloud iam service-accounts create github-deployer --display-name "GitHub deployer" --project "$PROJECT"
  sleep 15
}
for ROLE in roles/run.admin roles/artifactregistry.writer; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$DEPLOYER" --role "$ROLE" \
    --condition=None --quiet >/dev/null
done
# It may run the job as kite-pipeline, but nothing more
gcloud iam service-accounts add-iam-policy-binding "$RUNNER" --project "$PROJECT" \
  --member "serviceAccount:$DEPLOYER" --role roles/iam.serviceAccountUser >/dev/null
ok "github-deployer can deploy the job, nothing else"

say "Step 3 of 4: Trust GitHub for your repository ($REPO) only"
gcloud iam workload-identity-pools describe "$POOL" --location global --project "$PROJECT" >/dev/null 2>&1 || \
  gcloud iam workload-identity-pools create "$POOL" --location global --project "$PROJECT" \
    --display-name "GitHub Actions"
if gcloud iam workload-identity-pools providers describe "$PROVIDER" --workload-identity-pool "$POOL" \
     --location global --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers update-oidc "$PROVIDER" --workload-identity-pool "$POOL" \
    --location global --project "$PROJECT" --attribute-condition "assertion.repository == '${REPO}'" >/dev/null
else
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" --workload-identity-pool "$POOL" \
    --location global --project "$PROJECT" --display-name "GitHub repo" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "assertion.repository == '${REPO}'"
fi
gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER" --project "$PROJECT" \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${REPO}" \
  >/dev/null
ok "only $REPO can deploy"

say "Step 4 of 4: Daily schedule (4:30 PM IST, Monday to Friday)"
URI="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/jobs/kite-daily:run"
ACTION=create
gcloud scheduler jobs describe kite-daily-trigger --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 && ACTION=update
gcloud scheduler jobs "$ACTION" http kite-daily-trigger --location "$REGION" --project "$PROJECT" \
  --schedule "30 16 * * 1-5" --time-zone "Asia/Kolkata" --uri "$URI" --http-method POST \
  --oauth-service-account-email "$RUNNER" >/dev/null
ok "scheduled (it will start working after the first deploy from GitHub)"

echo
echo "============================================================"
echo " DONE. Send these 3 lines to Claude (they are not secrets):"
echo "   GCP_PROJECT=${PROJECT}"
echo "   WIF_PROVIDER=projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"
echo "   DEPLOY_SA=${DEPLOYER}"
echo "============================================================"
