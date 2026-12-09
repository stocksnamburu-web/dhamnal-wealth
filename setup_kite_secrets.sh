#!/usr/bin/env bash
# One time: store your Kite API key and API secret in Google Secret Manager.
# Run in Cloud Shell:  bash setup_kite_secrets.sh
# What you type is hidden and never shown on screen or saved in history.
set -euo pipefail
PROJECT="damnal-wealth"
gcloud config set project "${PROJECT}" >/dev/null
gcloud services enable secretmanager.googleapis.com

store() {  # store NAME PROMPT
  local name="$1" value
  read -r -s -p "$2: " value; echo
  if [ -z "${value}" ]; then echo "Nothing typed; ${name} skipped."; return; fi
  if gcloud secrets describe "${name}" >/dev/null 2>&1; then
    printf %s "${value}" | gcloud secrets versions add "${name}" --data-file=- >/dev/null
  else
    printf %s "${value}" | gcloud secrets create "${name}" --data-file=- --replication-policy=automatic >/dev/null
  fi
  echo "Saved ${name}."
}

store kite-api-key    "Paste your Kite API key (from developers.kite.trade)"
store kite-api-secret "Paste your Kite API secret (from developers.kite.trade)"

# The daily login token lives here; the login page fills it each morning.
gcloud secrets describe kite-access-token >/dev/null 2>&1 || \
  gcloud secrets create kite-access-token --replication-policy=automatic >/dev/null
echo "Done. Secrets ready: kite-api-key, kite-api-secret, kite-access-token."
