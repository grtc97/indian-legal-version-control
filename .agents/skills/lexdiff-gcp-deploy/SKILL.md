---
name: lexdiff-gcp-deploy
description: Use when deploying LexDiff to Google Cloud, changing environment variables, IAM, BigQuery or Secret Manager configuration.
---

# Deploying LexDiff on Google Cloud

Region: **asia-south1 (Mumbai)** for Cloud Run and BigQuery.

1. One-time setup: `./deploy/setup_gcp.sh <PROJECT_ID>` (enables APIs, creates the `lexdiff-run` service account with BigQuery Data Viewer + Job User + Secret Accessor + Vertex AI User, stores the Gemini key in Secret Manager, creates the `lexdiff` dataset, a private bucket `<PROJECT_ID>-lexdiff-store` and the `lexdiff-auth-secret` that signs sign-in tokens).
2. Load law data: `./deploy/load_bigquery.sh <PROJECT_ID>` after every change to `data/law_events.csv`
   (table `lexdiff.law_events`; the older `lexdiff.law_versions` is kept for rollback).
3. Before deploying, from `backend/`: `python -m scripts.check_gemini --ping` (model IDs work for this key), then
   `python -m scripts.warm_cache` so `data/seed_cache/` holds live results for the samples (shipped in the image,
   so the demo is instant from the first click).
4. Deploy: `MIN_INSTANCES=0 ./deploy/deploy.sh <PROJECT_ID>` (add `LEXDIFF_AI_ENABLED=false` before it to keep the AI off) (Cloud Build from the Dockerfile → Cloud Run with `--memory=1Gi
   --timeout=120 --concurrency=40 --min-instances=1 --max-instances=1`, with the bucket mounted at `/data`). `MIN_INSTANCES=0` before
   the command changes the minimum (1 is billed while idle, 0 adds a cold start). The script then calls `/api/health` and fails unless
   `law_source == "bigquery"` and `gemini_configured == true`.
5. Public URL (once): `./deploy/setup_hosting.sh <PROJECT_ID>` creates the Firebase Hosting site `lexdiff` and
   releases a rewrite of every path to the Cloud Run service (https://lexdiff.web.app), then health-checks it.
   Cloud Run redeploys need no Hosting step. Keep the direct Cloud Run URL working as the fallback. Hosting forwards
   requests for at most 60 s, so keep scans well under that.
6. After the event: `gcloud run services update lexdiff --region asia-south1 --min-instances 0`.

Cost and load limits (set in `deploy.sh`; override one for a deploy by putting `NAME=value` before the command):
- `LEXDIFF_DAILY_TOKEN_BUDGET` (60000), `LEXDIFF_DAILY_AI_CALLS`, `LEXDIFF_DAILY_SCANS_PER_USER`: reset at midnight India time. The
  counts are in the bucket (`usage.json`), so they survive a restart; no Redis needed. Tokens of a call cut off by a crash are lost.
  The budget cannot see other projects that share the Gemini balance.
- Kill switch, no deploy needed: `gcloud run services update lexdiff --region asia-south1 --update-env-vars LEXDIFF_AI_ENABLED=false`.
- `LEXDIFF_RATE_LIMIT_PER_MINUTE` (10): per visitor and endpoint, in memory, so it starts again when the instance restarts.
- `LEXDIFF_TRUSTED_HOPS` (2, measured on both live URLs on 24 Dec 2026): lexdiff.web.app sends "visitor, relay" and the relay changes
  with almost every request; the Cloud Run URL sends "visitor". 1 would count relays, so lexdiff.web.app would have no real limit.
  Someone typing fake addresses on the Cloud Run URL meets the higher limit of their last address (6 times the visitor limit).
  To measure again: open `/api/law/IPC/420/explain` once on each URL and read `forwarded_hops=N` in the Cloud Run log.
- `/api/health` shows the state under `ai`; a used-up budget does not fail the deploy.

Billing: after a billing account is linked or switched back on, both URLs can answer 503 for up to 30 minutes although the revision is
healthy. Check the revision's log for "LexDiff ready" and wait; do not redeploy. A push to GitHub does not deploy.

Accounts on the live site (the owner runs these; never print or commit `accounts.json`), from `backend/`:
1. `mkdir -p ../.store-live && gcloud storage cp gs://<PROJECT_ID>-lexdiff-store/accounts.json ../.store-live/` (skip the copy the first time)
2. `LEXDIFF_STORE_DIR=../.store-live python -m scripts.manage_accounts set <username> --role lawyer --name "Full Name"`
3. `gcloud storage cp ../.store-live/accounts.json gs://<PROJECT_ID>-lexdiff-store/accounts.json`, then delete `../.store-live`.
Removing an account this way leaves its watched cases in `watches.json`: copy and upload that file in the same steps.

Rules:
- Keep one instance: two would overwrite each other's changes to the files in the bucket. Move to a database before scaling out.
- `--set-env-vars` replaces the whole list: add every new setting to `deploy.sh`, not by hand on Cloud Run.
- Never put secrets in code or env files that are committed; use Secret Manager.
- The app must still start if BigQuery is unreachable (CSV fallback) and must still answer if Gemini fails (regex extraction + template redlines).
- Bump `CACHE_VERSION` in `backend/app/cache.py` when prompts, law data or the result schema change (model IDs are
  already part of the cache key), then re-run `scripts.warm_cache`.
- Model IDs come from env vars (`LEXDIFF_MODEL_EXTRACT`, `LEXDIFF_MODEL_REASON`, `LEXDIFF_MODEL_FALLBACK` as a
  comma-separated chain). Add `--set-env-vars` in `deploy.sh` if production should differ from `config.py` defaults.
- `frontend/package-lock.json` must be committed: the Dockerfile uses `npm ci`.
