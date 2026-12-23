#!/usr/bin/env bash
# Load (or reload) the law events into BigQuery. Usage: ./deploy/load_bigquery.sh <PROJECT_ID>
# The older table lexdiff.law_versions is left alone, so the previous version of the app can still be rolled back to.
set -euo pipefail
PROJECT_ID="${1:?Usage: load_bigquery.sh <PROJECT_ID>}"
bq load --replace --source_format=CSV --skip_leading_rows=1 --allow_quoted_newlines \
  "${PROJECT_ID}:lexdiff.law_events" data/law_events.csv \
  event_id:STRING,act:STRING,section:STRING,event_type:STRING,event_date:DATE,end_date:DATE,jurisdiction:STRING,law_type:STRING,applies_to:STRING,successor_act:STRING,successor_section:STRING,change_category:STRING,penalty_change:STRING,contested:BOOLEAN,title:STRING,text_before:STRING,text_after:STRING,key_delta:STRING,instrument:STRING,judgment_id:STRING,source_citation:STRING,source_url:STRING,verified:BOOLEAN,verified_by:STRING,verified_on:DATE
bq query --use_legacy_sql=false "SELECT event_type, COUNT(*) n FROM \`${PROJECT_ID}.lexdiff.law_events\` GROUP BY 1"
