#!/usr/bin/env bash
# One-time Google Cloud setup for LexDiff. Usage: ./deploy/setup_gcp.sh <PROJECT_ID>
set -euo pipefail
PROJECT_ID="${1:?Usage: setup_gcp.sh <PROJECT_ID>}"
REGION="asia-south1"
SA="lexdiff-run@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  bigquery.googleapis.com secretmanager.googleapis.com storage.googleapis.com generativelanguage.googleapis.com aiplatform.googleapis.com

# Runtime service account with least privilege
gcloud iam service-accounts create lexdiff-run --display-name="LexDiff Cloud Run" || true
for ROLE in roles/bigquery.dataViewer roles/bigquery.jobUser roles/secretmanager.secretAccessor roles/aiplatform.user; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${SA}" --role="$ROLE" --condition=None >/dev/null
done

# Gemini API key in Secret Manager (paste the key when prompted)
if ! gcloud secrets describe gemini-api-key >/dev/null 2>&1; then
  read -rsp "Gemini API key: " KEY; echo
  printf "%s" "$KEY" | gcloud secrets create gemini-api-key --data-file=- --replication-policy=automatic
fi

# Secret that signs sign-in tokens. Replacing it signs everyone out.
if ! gcloud secrets describe lexdiff-auth-secret >/dev/null 2>&1; then
  python3 -c "import secrets; print(secrets.token_urlsafe(48), end='')" \
    | gcloud secrets create lexdiff-auth-secret --data-file=- --replication-policy=automatic
fi

# Private bucket for accounts, usage, sign-offs and watched cases. Old versions are kept, so a bad change can be undone.
BUCKET="gs://${PROJECT_ID}-lexdiff-store"
if ! gcloud storage buckets describe "$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "$BUCKET" --location="$REGION" --uniform-bucket-level-access --public-access-prevention
fi
gcloud storage buckets update "$BUCKET" --versioning >/dev/null
gcloud storage buckets add-iam-policy-binding "$BUCKET" --member="serviceAccount:${SA}" --role=roles/storage.objectUser >/dev/null

# BigQuery dataset in Mumbai
bq --location="$REGION" mk -d "${PROJECT_ID}:lexdiff" || true
echo "Setup done. Next: ./deploy/load_bigquery.sh $PROJECT_ID && ./deploy/deploy.sh $PROJECT_ID"
