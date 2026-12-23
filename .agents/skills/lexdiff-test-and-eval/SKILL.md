---
name: lexdiff-test-and-eval
description: Use when running, adding or fixing tests, measuring LexDiff's accuracy or latency, or checking a change did not break the sample cases. Covers pytest, ruff, the evaluation harness and the Gemini check script.
---

# Testing and evaluating LexDiff

All commands run from `backend/` in the existing Python env (ask before creating an env or installing anything).

## Unit and API tests (free, no network)
- `pytest`: tests in `backend/tests/`. `conftest.py` stubs Gemini and isolates both cache layers, so tests never make
  paid calls or read seeded results. Keep it that way.
- `ruff check .`: lint (config in `pyproject.toml`).
- Every bug fix gets a regression test next to related tests (`test_api.py` for HTTP behaviour,
  `test_verifier_formats.py` for citation parsing, `test_applicability.py` for legal rules).

## Accuracy and latency evaluation
- Ground truth: `eval/expected.json` (facts, citations, statuses, mappings per sample, from the project brief).
- `python -m eval.run_eval --mode fallback`: no Gemini (regex extraction + template redlines). Must stay at 100%.
- `python -m eval.run_eval --mode live`: real Gemini (costs a little; ask first). Reports fact accuracy, citation
  recall/extras, status and mapping accuracy, verified redlines, tool calls, tokens, latency.
- Results go to `eval/results/<mode>.json`. Record headline numbers in `documentation.md` §6 (private, not in the repo).
- `python -m eval.run_cases`: the wider test set (`scenarios.py`: 117 synthetic documents; `rulings.json`: High Court rulings).
  Free without Gemini; `--mode live` is paid (one call per document). `wrong` must stay 0; `cautious` (Needs review where the law
  gives an answer) is safe and worth lowering. The `petition` style is held out: never tune the reader on it.
- Expected answers state the law, not LexDiff's output. Never change one to make a test pass.
- Adding a sample: put PDF + DOCX in `samples/`, add it to `SAMPLES` in `app/main.py` and to `eval/expected.json`.

Live runs, `warm_cache` and the update agent count towards `LEXDIFF_DAILY_TOKEN_BUDGET` on this computer. When the owner has approved
a paid run that needs more, put `LEXDIFF_DAILY_TOKEN_BUDGET=0` before that one command. Otherwise later documents silently become
fallback results: check `documents_with_fallback` in the summary.

## Gemini checks (before a live eval or deploy)
- `python -m scripts.check_gemini`: lists models the key can use and flags configured IDs that are not listed (free).
- `--ping` sends a 5-token prompt to each configured model (tiny cost).
- 503 = model overloaded (temporary), 429 = no quota on this key/tier, 404 = model not available to this key.
