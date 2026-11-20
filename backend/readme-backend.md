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
              ├─ cache.get()            file hash + model IDs + CACHE_VERSION; runtime cache, then data/seed_cache/
              ├─ data_store.get_index() law rows (BigQuery, else data/laws.csv)
              ├─ extract.extract()      Gemini structured output → ExtractedCase   | fallback: regex extractor
              ├─ applicability.assess_case()   deterministic legal rules → Assessment per citation
              ├─ redline.draft_redlines()      one Gemini call + lookup_section tool | fallback: templates
              ├─ verify.verify_all()           every reference checked against data and engine
              └─ AnalysisResult (+ audit_trace, warnings) → cache.put() unless a step fell back
```

## Modules (`app/`)

| Module | Responsibility |
|---|---|
| `main.py` | Routes, upload limits, friendly errors, JSON 404 for unknown `/api` paths, SPA serving |
| `config.py` | Paths, `.env` loader, `Settings` (model IDs, fallback chain, timeouts, BigQuery table) |
| `models.py` | Pydantic models shared by API, pipeline and Gemini structured output |
| `pipeline.py` | Orchestrates the steps, builds the audit trace and lawyer-facing warnings, caching policy |
| `audit.py` | `timed_step` context manager; reads function calls from the SDK history |
| `gemini_client.py` | Client with timeout and short retries; model fallback chain within a time budget; token usage |
| `extract.py` | PDF (native to Gemini) / DOCX (python-docx text) / TXT; regex fallback for citations and dates |
| `applicability.py` | The legal rules (1 July 2024 transition, BNSS s.531, regulations, missing dates) |
| `lookup.py` | `lookup_section` tool Gemini calls during drafting |
| `redline.py` | Batched Gemini drafting, tolerant JSON parsing, deterministic in-place reference rewriting (template redlines and Needs-review previews) |
| `verify.py` | Span-aware citation parser (all common styles, capitals, "Section X or Section Y of the…"); flags unknown sections, engine mismatches and redlines that do not cite the engine's target |
| `precedent_engine.py` | Deterministic precedent matcher and binding-hierarchy rules (Art. 141 / same-state HC / persuasive) |
| `precedent_brief.py` | `lookup_judgment` tool, Gemini precedent brief with deterministic fallback, citation verifier |
| `law_diff.py` | Old vs new provision; cached Gemini explanation with curated fallback |
| `comparator.py` | Bihar vs UP table (deterministic) + cached Gemini drafting-impact summary |
| `export_docx.py` | `.docx` redline report incl. the Needs Lawyer Review section |
| `cache.py` | Runtime + seed cache |
| `data_store.py` | Law rows, act/section normalisation, BigQuery loader with CSV fallback |
| `prompts.py` | All prompts (prototype them in Google AI Studio) |

## Other folders

- `tests/`: pytest; `conftest.py` stubs Gemini and isolates caches for every test.
- `eval/`: `expected.json` ground truth + `run_eval.py`; results in `eval/results/`.
- `scripts/`: `check_gemini.py` (which models the key can use), `warm_cache.py` (build `data/seed_cache/` with live Gemini).

## Conventions

- Every Gemini step has a deterministic fallback and records why it fell back in the trace.
- Gemini never decides which law applies; it drafts and explains on top of engine decisions.
- Bug fix → regression test. Prompt/data/schema change → bump `CACHE_VERSION` and re-run `scripts.warm_cache`.
