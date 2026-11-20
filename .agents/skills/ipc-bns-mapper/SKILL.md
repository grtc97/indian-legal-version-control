---
name: ipc-bns-mapper
description: Use when adding or editing rows in data/laws.csv, or when mapping an old Indian criminal-law provision (IPC, CrPC, Indian Evidence Act) to its new equivalent (BNS, BNSS, BSA). Enforces LexDiff's data schema and verification rules.
---

# IPC → BNS mapping (LexDiff data rules)

LexDiff's legal correctness depends on `data/laws.csv`. Follow these rules for every row.

## Schema
`old_act, old_section, new_act, new_section, law_type, jurisdiction, effective_from, effective_to, change_category, offence_title, old_summary, new_summary, key_delta, source_citation, source_url, verified`

- `old_act` / `new_act`: canonical codes `IPC, BNS, CrPC, BNSS, IEA, BSA`, or the instrument name for regulations.
- `law_type`: `substantive` (IPC/BNS), `procedural` (CrPC/BNSS), `evidence` (IEA/BSA), `regulation`, `constitutional`.
- `effective_from`: `2024-07-01` for the three new criminal laws.
- `change_category`: exactly one of `Valid | Renumbered | Changed | Repealed`.
  - **Renumbered**: same substance, new number.
  - **Changed**: punishment, ingredients, procedure or conditions differ. Say exactly what in `key_delta`.
  - **Repealed**: no corresponding provision; leave `new_act` and `new_section` empty.
- Sub-sections in brackets: `318(4)`, `35(3)`.
- Quote any field containing a comma.

## Verification (mandatory)
1. Check both sections against the bare Acts on India Code (https://www.indiacode.nic.in/).
2. Cross-check the mapping with the official MHA / BPR&D comparison table.
3. Only then set `verified=true`. Never invent a mapping; if unsure, do not add the row.

## After editing
- Run `cd backend && pytest && python -m eval.run_eval --mode fallback` (the CSV must load, all scenario tests must
  pass, and the sample evaluation must stay at 100%).
- Bump `CACHE_VERSION` in `backend/app/cache.py` (cached answers depend on the data), then re-run
  `python -m scripts.warm_cache` so the bundled sample results match.
- Reload BigQuery: `./deploy/load_bigquery.sh <PROJECT_ID>`.
- If you add a new Act or instrument, add its spellings to `_ACT_ALIASES` in `data_store.py`, and for criminal codes to
  `_ACTS` in `verify.py`, with a test in `tests/test_verifier_formats.py`.
