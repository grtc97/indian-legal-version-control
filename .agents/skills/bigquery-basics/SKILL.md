---
name: bigquery-basics
description: Official Google skill for managing BigQuery datasets, tables, and data ingestion via bq CLI, SQL, and client libraries. Covers schema design, CSV loading, query optimization, resource attribution tagging, and IAM permissions.
---

# Google BigQuery Basics (Official Agent Skill)

**Official Source:** `https://github.com/google/skills/tree/main/skills/cloud/bigquery-basics` (Google LLC)  
**Documentation:** [BigQuery Documentation](https://cloud.google.com/bigquery/docs)

Use this skill when creating BigQuery datasets, provisioning tables, defining schemas, loading CSV/Parquet data, running SQL queries, or setting up service account access.

---

## 1. Core Principles

- **Separation of Compute & Storage:** BigQuery scales storage and query execution independently.
- **Explicit Schema Definitions:** Avoid relying on auto-detection for production or legal datasets; declare types explicitly (`STRING`, `DATE`, `BOOLEAN`, `TIMESTAMP`).
- **Resource Attribution & Labels:** Tag query jobs and tables with metadata labels for auditing, cost tracking, and operational attribution.
- **Graceful Fallbacks:** Production services connecting to BigQuery should maintain local caching or bundled fallbacks if network or IAM boundaries block queries.

---

## 2. Dataset & Table Management (`bq` CLI)

### Creating a Regional Dataset
Datasets should be co-located with your compute services (e.g., `asia-south1` for Mumbai):
```bash
bq --location="<REGION>" mk -d "<PROJECT_ID>:<DATASET_NAME>"
```

### Loading Data from CSV (`bq load`)
When ingesting CSV records containing text with commas, newlines, or headers:
```bash
bq load \
  --project_id="<PROJECT_ID>" \
  --location="<REGION>" \
  --replace \
  --source_format=CSV \
  --skip_leading_rows=1 \
  --allow_quoted_newlines \
  "<PROJECT_ID>:<DATASET_NAME>.<TABLE_NAME>" \
  "<LOCAL_CSV_PATH>" \
  "<COLUMN_SCHEMA>"
```

#### Example Schema String:
```
old_act:STRING,old_section:STRING,new_act:STRING,new_section:STRING,law_type:STRING,jurisdiction:STRING,effective_from:DATE,effective_to:DATE,change_category:STRING,offence_title:STRING,old_summary:STRING,new_summary:STRING,key_delta:STRING,source_citation:STRING,source_url:STRING,verified:BOOLEAN
```

---

## 3. Querying & Validation

### Executing SQL Queries
Always prefer Standard SQL (`--use_legacy_sql=false`):
```bash
bq query \
  --project_id="<PROJECT_ID>" \
  --use_legacy_sql=false \
  "SELECT change_category, COUNT(*) as count FROM \`<PROJECT_ID>.<DATASET_NAME>.<TABLE_NAME>\` GROUP BY 1"
```

### Dry Run Cost & Validation
Validate syntax and estimate scanned bytes without executing:
```bash
bq query \
  --project_id="<PROJECT_ID>" \
  --use_legacy_sql=false \
  --dry_run \
  "SELECT * FROM \`<PROJECT_ID>.<DATASET_NAME>.<TABLE_NAME>\` WHERE verified = true"
```

---

## 4. IAM & Service Account Access

Grant minimal required roles to the compute identity accessing BigQuery:
```bash
# Data Viewer (read table schemas and data)
gcloud projects add-iam-policy-binding "<PROJECT_ID>" \
  --member="serviceAccount:<SA_EMAIL>" \
  --role="roles/bigquery.dataViewer"

# Job User (run queries)
gcloud projects add-iam-policy-binding "<PROJECT_ID>" \
  --member="serviceAccount:<SA_EMAIL>" \
  --role="roles/bigquery.jobUser"
```
