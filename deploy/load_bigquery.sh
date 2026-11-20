#!/usr/bin/env bash
# Load (or reload) the versioned law data into BigQuery. Usage: ./deploy/load_bigquery.sh <PROJECT_ID>
set -euo pipefail
PROJECT_ID="${1:?Usage: load_bigquery.sh <PROJECT_ID>}"
bq load --replace --source_format=CSV --skip_leading_rows=1 --allow_quoted_newlines \
  "${PROJECT_ID}:lexdiff.law_versions" data/laws.csv \
  old_act:STRING,old_section:STRING,new_act:STRING,new_section:STRING,law_type:STRING,jurisdiction:STRING,effective_from:DATE,effective_to:DATE,change_category:STRING,offence_title:STRING,old_summary:STRING,new_summary:STRING,key_delta:STRING,source_citation:STRING,source_url:STRING,verified:BOOLEAN
bq query --use_legacy_sql=false "SELECT change_category, COUNT(*) n FROM \`${PROJECT_ID}.lexdiff.law_versions\` GROUP BY 1"
