---
name: cloud-run-basics
description: Official Google skill for developing, deploying, and managing containerized applications, jobs, and worker pools on Cloud Run. Guides gcloud run commands, environment variables, Secret Manager integration, traffic routing, resource sizing, and health checks.
---

# Google Cloud Run Basics (Official Agent Skill)

**Official Source:** `https://github.com/google/skills/tree/main/skills/cloud/cloud-run-basics` (Google LLC)  
**Documentation:** [Cloud Run Documentation](https://cloud.google.com/run/docs)

Use this skill when creating, configuring, deploying, sizing, or troubleshooting serverless container services on Google Cloud Run.

---

## 1. Core Principles

- **Single Deployable Unit:** Run HTTP services, background jobs, or worker pools packaged as OCI-compliant container images.
- **Stateless & Scalable:** Services scale to zero by default or maintain warm instances (`--min-instances`) to eliminate cold starts.
- **Secure by Default:** Mount secrets through Secret Manager rather than baking them into images or committing them to environment files.
- **Regional Deployment:** Cloud Run services and connected datasets (e.g., BigQuery) should reside in the same region (e.g., `asia-south1` Mumbai) to minimize latency and egress costs.

---

## 2. Deploying a Service (`gcloud run deploy`)

### Standard Deployment Syntax
```bash
gcloud run deploy <SERVICE_NAME> \
  --project="<PROJECT_ID>" \
  --region="<REGION>" \
  --source="." \
  --service-account="<SERVICE_ACCOUNT_EMAIL>" \
  --allow-unauthenticated \
  --memory="1Gi" \
  --cpu="1" \
  --min-instances=1 \
  --max-instances=5 \
  --timeout=120 \
  --set-secrets="<ENV_VAR>=<SECRET_NAME>:latest" \
  --set-env-vars="<KEY1>=<VAL1>,<KEY2>=<VAL2>"
```

### Critical Flags & Parameters

| Flag | Purpose & Best Practice |
|---|---|
| `--source .` | Builds the container from the local directory using Cloud Build; removes the need for local Docker builds. |
| `--region` | Target GCP region (e.g., `asia-south1` for Mumbai). |
| `--min-instances` | Keep `>= 1` during critical demo hours to ensure zero cold starts; scale to `0` afterwards. |
| `--max-instances` | Prevents runaway costs under traffic spikes (e.g., 5–10 for demos). |
| `--timeout` | Maximum request duration in seconds (default 300s, recommend 120s for web APIs). |
| `--memory` / `--cpu` | Resource allocation (1Gi / 1 CPU handles FastAPI + React web UI comfortably). |
| `--set-secrets` | Injects secrets from Google Secret Manager into environment variables at runtime. |
| `--set-env-vars` | Sets runtime environment variables for the service. |
| `--service-account` | User-managed service account adhering to least privilege (e.g., `roles/run.invoker`, `roles/secretmanager.secretAccessor`). |

---

## 3. Secret Management & IAM Integration

### Creating Secrets for Cloud Run
```bash
# Create secret and populate from stdin
printf "%s" "$SECRET_VALUE" | gcloud secrets create <SECRET_NAME> \
  --data-file=- \
  --replication-policy=automatic \
  --project="<PROJECT_ID>"

# Grant Secret Accessor role to the runtime service account
gcloud projects add-iam-policy-binding "<PROJECT_ID>" \
  --member="serviceAccount:<SA_EMAIL>" \
  --role="roles/secretmanager.secretAccessor"
```

---

## 4. Verification and Health Checks

Always verify deployment health immediately after `gcloud run deploy`:

```bash
# 1. Retrieve the deployed service URL
URL=$(gcloud run services describe <SERVICE_NAME> --project="<PROJECT_ID>" --region="<REGION>" --format='value(status.url)')

# 2. Probe the health check endpoint
curl -fsS --max-time 30 "$URL/api/health"

# 3. Stream real-time logs if health fails
gcloud beta run services logs tail <SERVICE_NAME> --project="<PROJECT_ID>" --region="<REGION>"
```

---

## 5. Teardown / Cost Optimization

Scale instances to zero when inactive:
```bash
gcloud run services update <SERVICE_NAME> \
  --project="<PROJECT_ID>" \
  --region="<REGION>" \
  --min-instances=0
```
