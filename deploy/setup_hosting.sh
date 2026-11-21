#!/usr/bin/env bash
# Short public URL: Firebase Hosting site "lexdiff" (https://lexdiff.web.app) that forwards every request to the
# Cloud Run service "lexdiff" in asia-south1. Same routing as firebase.json, done with the Firebase Hosting REST API
# and your gcloud login, so no Firebase CLI install is needed. Safe to re-run.
# Usage: ./deploy/setup_hosting.sh <PROJECT_ID> [SITE_ID]
#
# Notes: Hosting gives requests forwarded to Cloud Run 60 s (Cloud Run itself allows 120 s), and only a cookie named
# __session is passed through. The Cloud Run URL keeps working; this is an extra front door, not a replacement.
# Cloud Run redeploys (deploy.sh) need no Hosting step: the rewrite always targets the latest revision.
set -euo pipefail
PROJECT_ID="${1:?Usage: setup_hosting.sh <PROJECT_ID> [SITE_ID]}"
SITE_ID="${2:-lexdiff}"
REGION="asia-south1"
SERVICE="lexdiff"
API="https://firebasehosting.googleapis.com/v1beta1"

call() {  # call METHOD URL [JSON]: authenticated request, prints the response body, fails on HTTP errors
  curl -fsS -X "$1" "$2" \
    -H "Authorization: Bearer $(gcloud auth print-access-token)" \
    -H "x-goog-user-project: ${PROJECT_ID}" -H "Content-Type: application/json" \
    ${3:+-d "$3"}
}

gcloud services enable firebase.googleapis.com firebasehosting.googleapis.com --project "$PROJECT_ID"

# Add Firebase to the Google Cloud project once (a 404 means it has not been added yet).
if ! call GET "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}" >/dev/null 2>&1; then
  call POST "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}:addFirebase" '{}' >/dev/null
  echo "Added Firebase to ${PROJECT_ID}; waiting a few seconds"; sleep 15
fi

# Create the site if missing. Site IDs are global: if the name is taken by someone else this fails; pick another.
if ! call GET "${API}/projects/${PROJECT_ID}/sites/${SITE_ID}" >/dev/null 2>&1; then
  call POST "${API}/projects/${PROJECT_ID}/sites?siteId=${SITE_ID}" '{}' >/dev/null
  echo "Created Hosting site ${SITE_ID}"
fi

# New version whose only content is the rewrite to Cloud Run, then release it.
VERSION="$(call POST "${API}/sites/${SITE_ID}/versions" \
  "{\"config\":{\"rewrites\":[{\"glob\":\"**\",\"run\":{\"serviceId\":\"${SERVICE}\",\"region\":\"${REGION}\"}}]}}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
call PATCH "${API}/${VERSION}?updateMask=status" '{"status":"FINALIZED"}' >/dev/null
call POST "${API}/sites/${SITE_ID}/releases?versionName=${VERSION}" '{}' >/dev/null
URL="https://${SITE_ID}.web.app"
echo "Released ${VERSION} -> ${URL}"

# Smoke test through the Hosting front door (new sites can take a minute to answer).
for _ in 1 2 3 4 5 6; do
  if HEALTH="$(curl -fsS --max-time 30 "${URL}/api/health")"; then echo "$HEALTH"; echo "Hosting OK: ${URL}"; exit 0; fi
  sleep 10
done
echo "FAIL: ${URL}/api/health did not respond" >&2
exit 1
