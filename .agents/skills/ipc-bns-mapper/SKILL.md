---
name: ipc-bns-mapper
description: Use when adding or editing rows in data/law_events.csv (new or amended Acts, state amendments, ordinances, court rulings on a section), or when mapping an old Indian criminal-law provision (IPC, CrPC, Indian Evidence Act) to its new equivalent (BNS, BNSS, BSA). Enforces LexDiff's data schema and verification rules.
---

# Law events (LexDiff data rules)

LexDiff's legal correctness depends on `data/law_events.csv`. Each row is ONE dated event in the life of ONE section, from
either way a law changes: legislation or precedent. Follow these rules for every row.

## Schema
`event_id, act, section, event_type, event_date, end_date, jurisdiction, law_type, applies_to, successor_act, successor_section,
change_category, penalty_change, contested, title, text_before, text_after, key_delta, instrument, judgment_id, source_citation,
source_url, verified, verified_by, verified_on`

- `act`: canonical codes `IPC, BNS, CrPC, BNSS, IEA, BSA, IT Act`, or the instrument name for regulations.
- `event_type`: legislation `Enacted | Amended | Replaced | Repealed | Ordinance | Not in force`; precedent
  `Struck down | Read down | Stayed`. A section struck down only in part is `Read down`.
- `event_date`: when legislation took effect, or when the court decided. Never estimate a date; leave the row out instead.
- `end_date`: when an ordinance lapsed, a stay was lifted or a ruling was reversed. Empty while the event is live.
- `jurisdiction`: `IN`, or a state code (`UP`, `MH`) for a state's own change to a central Act.
- `law_type`: `substantive` (IPC/BNS), `procedural` (CrPC/BNSS), `evidence` (IEA/BSA), `regulation`, `constitutional`.
- `applies_to`: for court events `from_beginning` (the default), or `from_judgment` only if the court itself said so.
- `successor_act`, `successor_section`, `change_category` (`Renumbered` = same substance; `Changed` = punishment, ingredients,
  procedure or conditions differ): only for `Replaced`. Say exactly what changed in `key_delta`.
- `penalty_change`: `lighter` or `heavier`, only for penal sections and only when the bare Acts show it.
  Where the IPC states no amount the fine is unlimited (IPC 63, BNS 8), so a new maximum fine is `lighter`, never "raised".
  If only some cases become lighter (IPC 427, 152), say which in `key_delta`.
- `contested`: `true` when courts have not settled the point. It then always gives Needs review.
- `judgment_id`: required for court events; add the record to `data/judgments.json` with `"record_type": "section_history"`.
- Sub-sections in brackets: `318(4)`, `35(3)`. Quote any field containing a comma.

## Verification (mandatory)
1. Check both sections against the bare Acts on India Code (https://www.indiacode.nic.in/).
2. Cross-check the mapping with the official MHA / BPR&D comparison table.
3. For a court event, read the judgment itself, not a report of it.
4. Only a lawyer signs a record off, in the app's Review screen (their name and the date are stored with it). Never set
   `verified=true` yourself. Editing a signed record, or its judgment, cancels the sign-off: say so when you do it. Never invent
   a mapping; if unsure, do not add the row. Unverified court, state and not-in-force events show as Needs review.

## Records from the update agent
`python -m scripts.update_agent` drafts rows with quoted evidence; `approve` adds one as `verified=false`. Steps 1-4 above still
apply: approval means "worth recording", not "signed off by a lawyer".
- Code sets where a record applies: a State Act → that state; a High Court ruling → `jurisdiction=IN`, with the court and state on
  its judgment record (the engine treats it as binding only in the states that court serves).
- `find` saves every 10 documents: it is safe to stop and rerun. Keep `DOWNLOADS_PER_SITE` at 4 (court servers).
- Run `find` at least monthly: Delhi's page holds one month. For a High Court it does not list, download the judgment and use
  `read --file ... --state <State>`.

## After editing
- Run `cd backend && pytest && python -m eval.run_eval --mode fallback` (the CSV must load, all scenario tests must
  pass, and the sample evaluation must stay at 100%).
- Bump `CACHE_VERSION` in `backend/app/cache.py` (cached answers depend on the data), then re-run
  `python -m scripts.warm_cache` so the bundled sample results match.
- Reload BigQuery: `./deploy/load_bigquery.sh <PROJECT_ID>`.
- If you add a new Act or instrument, add its spellings to `_ACT_ALIASES` in `data_store.py`, and for criminal codes to
  `_ACTS` in `verify.py`, with a test in `tests/test_verifier_formats.py`.
