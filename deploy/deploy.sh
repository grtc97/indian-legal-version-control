#!/usr/bin/env bash
# Build with Cloud Build, deploy to Cloud Run (Mumbai), then smoke-test /api/health.
# Usage: ./deploy/deploy.sh <PROJECT_ID>
#
# Defaults: 1 GiB memory, 120 s timeout. Override any setting below for one deploy, for example:
#   MIN_INSTANCES=0 LEXDIFF_DAILY_TOKEN_BUDGET=30000 ./deploy/deploy.sh <PROJECT_ID>
#
# MIN_INSTANCES: 1 (default) is billed all day even when nobody visits; 0 costs nothing while idle, but the first visitor after a
#   quiet spell waits for a cold start.
# --concurrency 40: the scans block a thread each, and FastAPI has 40 threads for them. More requests would only wait inside the app.
#
# Limits (backend/app/usage.py, ratelimit.py); 0 = no limit. --set-env-vars replaces the whole list, so every setting must be here,
# and a value changed by hand on Cloud Run is lost at the next deploy.
# Stop all Gemini calls at once, without a deploy:
#   gcloud run services update lexdiff --region asia-south1 --update-env-vars LEXDIFF_AI_ENABLED=false
#
# Accounts, usage, sign-offs and watched cases live in the private bucket <PROJECT_ID>-lexdiff-store, mounted at /data.
# Keep --max-instances 1: one shared budget and visitor limit, and two instances writing the same file could lose each other's changes.
set -euo pipefail
PROJECT_ID="${1:?Usage: deploy.sh <PROJECT_ID>}"
REGION="asia-south1"
MIN_INSTANCES="${MIN_INSTANCES:-1}"
LIMITS="LEXDIFF_AI_ENABLED=${LEXDIFF_AI_ENABLED:-true}"
LIMITS+=",LEXDIFF_DAILY_TOKEN_BUDGET=${LEXDIFF_DAILY_TOKEN_BUDGET:-60000}"
LIMITS+=",LEXDIFF_DAILY_AI_CALLS=${LEXDIFF_DAILY_AI_CALLS:-300}"
LIMITS+=",LEXDIFF_DAILY_SCANS_PER_USER=${LEXDIFF_DAILY_SCANS_PER_USER:-20}"
LIMITS+=",LEXDIFF_RATE_LIMIT_PER_MINUTE=${LEXDIFF_RATE_LIMIT_PER_MINUTE:-10}"
LIMITS+=",LEXDIFF_TRUSTED_HOPS=${LEXDIFF_TRUSTED_HOPS:-2}"
APP_UID=1000  # the lexdiff user in the Dockerfile, so the app may write to the mounted bucket

gcloud run deploy lexdiff \
  --project "$PROJECT_ID" --region "$REGION" --source . \
  --service-account "lexdiff-run@${PROJECT_ID}.iam.gserviceaccount.com" \
  --allow-unauthenticated --memory=1Gi --cpu=1 --concurrency=40 --min-instances="$MIN_INSTANCES" --max-instances=1 --timeout=120 \
  --execution-environment=gen2 \
  --add-volume=name=store,type=cloud-storage,bucket="${PROJECT_ID}-lexdiff-store",mount-options="uid=${APP_UID};gid=${APP_UID}" \
  --add-volume-mount=volume=store,mount-path=/data \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest,LEXDIFF_AUTH_SECRET=lexdiff-auth-secret:latest \
  --set-env-vars LEXDIFF_BQ_TABLE="${PROJECT_ID}.lexdiff.law_events",LEXDIFF_STORE_DIR=/data,LOG_LEVEL=INFO,"$LIMITS"

URL="$(gcloud run services describe lexdiff --project "$PROJECT_ID" --region "$REGION" --format='value(status.url)')"
echo "Deployed: $URL"

# Smoke test: catches Secret Manager / IAM / BigQuery problems immediately.
HEALTH="$(curl -fsS --max-time 30 "$URL/api/health")" || { echo "FAIL: $URL/api/health did not respond" >&2; exit 1; }
echo "$HEALTH"
python3 - "$HEALTH" <<'EOF'
import json, sys
h = json.loads(sys.argv[1])
problems = []
if h.get("law_source") != "bigquery":
    problems.append(f"law_source={h.get('law_source')!r} (expected 'bigquery': check LEXDIFF_BQ_TABLE, "
                    "BigQuery Data Viewer + Job User roles, and that load_bigquery.sh ran)")
if h.get("gemini_configured") is not True:
    problems.append("gemini_configured is not true (check the gemini-api-key secret and Secret Accessor role)")
if problems:
    print("HEALTH CHECK FAILED:\n- " + "\n- ".join(problems), file=sys.stderr)
    sys.exit(1)
print(f"Health OK: {h.get('law_rows')} law events from BigQuery, Gemini configured.")
ai = h.get("ai") or {}  # shown, never a failure: a used-up budget is not a broken deploy
print(f"AI: {ai.get('state')}, {ai.get('tokens_today')} of {ai.get('daily_token_budget')} tokens used today.")
EOF
