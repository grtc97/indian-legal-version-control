# Backend

FastAPI app that serves the JSON API under `/api` and the built React app at `/`. Python 3.12.

## Setup and commands (run from `backend/`)

```bash
pip install -r requirements-backend.txt   # runtime deps (../requirements.txt) + pytest, httpx, ruff
pytest                                    # all tests; Gemini is stubbed, nothing is billed
ruff check .                              # lint (config in pyproject.toml)
python -m eval.run_eval --mode fallback   # accuracy + latency on the samples, no Gemini
uvicorn app.main:app --reload --port 8080 # API on :8080 (and the UI if frontend/dist exists)
```

Settings come from environment variables; a local `../.env` is loaded automatically by `app/config.py`
(it never overrides variables that are already set). See `../.env.example`.

## Request flow (`POST /api/analyze`)

```
main.py ──► pipeline.analyze()
              ├─ cache.get()            samples only: file hash + model IDs + CACHE_VERSION; runtime cache, then data/seed_cache/
              ├─ data_store.get_index() law events (BigQuery, else data/law_events.csv)
              ├─ extract.extract()      Gemini structured output → ExtractedCase   | fallback: regex extractor
              ├─ applicability.assess_case()   deterministic legal rules → Assessment per citation
              ├─ redline.draft_redlines()      one Gemini call + lookup_section tool | fallback: templates
              ├─ verify.verify_all()           every reference checked against data and engine
              ├─ goodlaw + precedent_engine    cited judgments no longer good law; binding orders the document misses
              └─ AnalysisResult (+ audit_trace, warnings) → cache.put() for samples, unless a step fell back
```

## Modules (`app/`)

| Module | Responsibility |
|---|---|
| `main.py` | Routes, upload limits, friendly errors, JSON 404 for unknown `/api` paths, SPA serving |
| `config.py` | Paths, `.env` loader, `Settings` (model IDs, fallback chain, timeouts, BigQuery table) |
| `models.py` | Pydantic models shared by API, pipeline and Gemini structured output |
| `pipeline.py` | Orchestrates the steps, builds the audit trace and lawyer-facing warnings, caching policy |
| `audit.py` | `timed_step` context manager; reads function calls from the SDK history |
| `gemini_client.py` | The only way to call Gemini: kill switch, daily budget, timeout and short retries, model fallback chain, and the tokens of every reply |
| `extract.py` | PDF (native to Gemini) / DOCX (python-docx text) / TXT; regex fallback for citations and dates |
| `applicability.py` | The legal rules (1 July 2024 transition, BNSS s.531, regulations, missing dates), then amendments, state changes and court rulings |
| `lookup.py` | `lookup_section` tool Gemini calls during drafting |
| `redline.py` | Batched Gemini drafting, tolerant JSON parsing, deterministic in-place reference rewriting (template redlines and Needs-review previews) |
| `verify.py` | Span-aware citation parser (all common styles, capitals, "Section X or Section Y of the…"); flags unknown sections, engine mismatches and redlines that do not cite the engine's target |
| `precedent_engine.py` | Deterministic precedent matcher and binding-hierarchy rules (Art. 141 / same-state HC / persuasive) |
| `precedent_brief.py` | `lookup_judgment` tool, Gemini precedent brief with deterministic fallback, citation verifier |
| `goodlaw.py` | Are the cited judgments still good law? Matches names and citations against `data/treatments.json`; lists what it cannot check |
| `on_date.py` | Ask by date: a section's text and status on a given day |
| `watch.py` | Case watch: saves citations, dates and a label; compares them with today's records on every view |
| `store.py` | JSON files the app writes (`LEXDIFF_STORE_DIR`): accounts, usage, sign-offs, watched cases. One instance only |
| `auth.py` | Accounts, PBKDF2 password hashes, signed 12-hour tokens, lockout, roles (`user`, `lawyer`, `admin`) |
| `usage.py` | Daily limits: documents per account, Gemini calls and tokens for the whole site (reset at midnight India time) |
| `ratelimit.py` | Requests per minute per visitor to the endpoints that can call Gemini (in memory) |
| `signoffs.py` | Lawyer sign-offs, tied to a fingerprint of the record and laid over the law data when it loads |
| `law_diff.py` | Old vs new provision and the section's timeline; cached Gemini explanation with curated fallback |
| `tracked_changes.py` | Accepted redlines as tracked changes in the lawyer's own `.docx`: small word-level edits, each redline placed whole or reported |
| `updates.py` | Update agent: scan official pages, Gemini drafts, code checks, approval queue (`data/update_queue.json`) |
| `timed_read.py` | Reads one downloaded file in a worker process, with a time limit |
| `export_docx.py` | `.docx` redline report incl. the Needs Lawyer Review section |
| `cache.py` | Runtime + seed cache |
| `data_store.py` | Law events and per-section timelines, act/section/state normalisation, BigQuery loader with CSV fallback |
| `prompts.py` | All prompts (prototype them in Google AI Studio) |

## API

| Method and path | Purpose |
|---|---|
| `GET /api/health` | Law data source and row count, models, and whether the AI is on, paused or switched off |
| `GET /api/samples`, `POST /api/analyze/sample/{id}` | The sample cases |
| `POST /api/analyze` | Scan a PDF, DOCX or TXT file (max 10 MB) |
| `GET /api/law/{act}/{section}`, `…/explain` | Old and new text with the timeline; the explanation |
| `GET /api/on-date`, `GET /api/authorities` | What a section said on a date; is a judgment still good law |
| `GET /api/judgments`, `POST /api/precedents/impact` | Binding orders, and the brief for a document |
| `POST /api/export`, `POST /api/export/tracked` | Redline report; the lawyer's own Word file with tracked changes |
| `POST /api/login`, `GET /api/me` | Sign in; the account and its use today |
| `GET /api/watches`, `POST`, `DELETE`, `…/read` | Case watch |
| `GET /api/review`, `POST /api/review/{id}` | Records to sign off |

## Limits

All are environment variables (see `../.env.example`); 0 means no limit.

| Setting | Default | What it limits |
|---|---|---|
| `LEXDIFF_AI_ENABLED` | true | Off switch for every Gemini call |
| `LEXDIFF_DAILY_TOKEN_BUDGET` | 60000 | Input, output and thinking tokens a day, whole site |
| `LEXDIFF_DAILY_AI_CALLS` | 300 | Gemini calls a day, whole site |
| `LEXDIFF_DAILY_SCANS_PER_USER` | 20 | Documents a day, each account |
| `LEXDIFF_RATE_LIMIT_PER_MINUTE` | 10 | Requests a minute from one visitor, for each endpoint that can call Gemini |

Daily counts reset at midnight India time and survive a restart; the per-minute limit is in memory. Over a limit, Gemini steps use their
fallback and say why; a visitor or account over its limit gets a 429 with a plain message.

## Who can do what

| | Visitor | `user` | `lawyer` | `admin` |
|---|---|---|---|---|
| Samples, law look-up, judgment check, saved explanations | yes | yes | yes | yes |
| Upload documents, new Gemini explanations, watch cases | | yes | yes | yes |
| See the review list | | | yes | yes |
| Sign a record off | | | yes | |
| See the whole site's usage | | | | yes |

## Other folders

- `tests/`: pytest; `conftest.py` stubs Gemini and isolates caches for every test.
- `eval/`: `expected.json` + `run_eval.py` (the samples); `scenarios.py`, `rulings.json` + `run_cases.py` (wider test set); results in
  `eval/results/`.
- `scripts/`: `check_gemini.py` (which models the key can use), `warm_cache.py` (build `data/seed_cache/` with live Gemini),
  `update_agent.py` (find new central and State Acts and court rulings, approve proposed records), `manage_accounts.py` (create, unlock, remove accounts).

## Conventions

- Every Gemini step has a deterministic fallback and records why it fell back in the trace.
- Gemini never decides which law applies; it drafts and explains on top of engine decisions.
- A new route that costs money or saves something needs `auth.signed_in` or `auth.need_role`.
- Bug fix → regression test. Prompt/data/schema change → bump `CACHE_VERSION` and re-run `scripts.warm_cache`.
