#!/usr/bin/env bash
# Build with Cloud Build, deploy to Cloud Run (Mumbai), then smoke-test /api/health.
# Usage: ./deploy/deploy.sh <PROJECT_ID>
#
# Defaults: 1 GiB memory, 120 s timeout, min 1 instance (no cold starts during live demos).
# After results, scale to zero to stop paying for the idle instance:
#   gcloud run services update lexdiff --region asia-south1 --min-instances 0
set -euo pipefail
PROJECT_ID="${1:?Usage: deploy.sh <PROJECT_ID>}"
REGION="asia-south1"

gcloud run deploy lexdiff \
  --project "$PROJECT_ID" --region "$REGION" --source . \
  --service-account "lexdiff-run@${PROJECT_ID}.iam.gserviceaccount.com" \
  --allow-unauthenticated --memory=1Gi --cpu=1 --min-instances=1 --max-instances=5 --timeout=120 \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest \
  --set-env-vars LEXDIFF_BQ_TABLE="${PROJECT_ID}.lexdiff.law_versions",LOG_LEVEL=INFO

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
print(f"Health OK: {h.get('law_rows')} law rows from BigQuery, Gemini configured.")
EOF
