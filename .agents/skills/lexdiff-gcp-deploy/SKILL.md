---
name: lexdiff-gcp-deploy
description: Use when deploying LexDiff to Google Cloud, changing environment variables, IAM, BigQuery or Secret Manager configuration.
---

# Deploying LexDiff on Google Cloud

Region: **asia-south1 (Mumbai)** for Cloud Run and BigQuery.

1. One-time setup: `./deploy/setup_gcp.sh <PROJECT_ID>` (enables APIs, creates the `lexdiff-run` service account with BigQuery Data Viewer + Job User + Secret Accessor + Vertex AI User, stores the Gemini key in Secret Manager, creates the `lexdiff` dataset).
2. Load law data: `./deploy/load_bigquery.sh <PROJECT_ID>` after every change to `data/laws.csv`.
3. Before deploying, from `backend/`: `python -m scripts.check_gemini --ping` (model IDs work for this key), then
   `python -m scripts.warm_cache` so `data/seed_cache/` holds live results for the samples (shipped in the image,
   so the demo is instant from the first click).
4. Deploy: `./deploy/deploy.sh <PROJECT_ID>` (Cloud Build from the Dockerfile → Cloud Run with `--memory=1Gi
   --timeout=120 --min-instances=1`). The script then calls `/api/health` and fails unless
   `law_source == "bigquery"` and `gemini_configured == true`.
5. Public URL (once): `./deploy/setup_hosting.sh <PROJECT_ID>` creates the Firebase Hosting site `lexdiff` and
   releases a rewrite of every path to the Cloud Run service (https://lexdiff.web.app), then health-checks it.
   Cloud Run redeploys need no Hosting step. Keep the direct Cloud Run URL working as the fallback. Hosting forwards
   requests for at most 60 s, so keep scans well under that.
6. After the event: `gcloud run services update lexdiff --region asia-south1 --min-instances 0`.

Rules:
- Never put secrets in code or env files that are committed; use Secret Manager.
- The app must still start if BigQuery is unreachable (CSV fallback) and must still answer if Gemini fails (regex extraction + template redlines).
- Bump `CACHE_VERSION` in `backend/app/cache.py` when prompts, law data or the result schema change (model IDs are
  already part of the cache key), then re-run `scripts.warm_cache`.
- Model IDs come from env vars (`LEXDIFF_MODEL_EXTRACT`, `LEXDIFF_MODEL_REASON`, `LEXDIFF_MODEL_FALLBACK` as a
  comma-separated chain). Add `--set-env-vars` in `deploy.sh` if production should differ from `config.py` defaults.
- `frontend/package-lock.json` must be committed: the Dockerfile uses `npm ci`.
