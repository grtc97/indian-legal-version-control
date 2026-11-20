# Agentic build log

How LexDiff is built with **Google Antigravity** and **Google Agent Skills**.
One row per agent task, appended when the task is verified. Factual entries only.

- **Skills** are in `.agents/skills/` (project skills) plus Google's official skills once installed (source noted below).
- **Verified by:** the evidence for the task, e.g. `pytest` count, `ruff` clean, `eval.run_eval` numbers, browser-agent
  screenshots, `/api/health` output.

## Before this log

Built before 20 Nov 2026, evening: the four features (Impact Scanner, Law Diff Explainer, Jurisdiction Comparator,
How it works + Pipeline Trace), 73 tests, the evaluation harness (fallback mode 100% on 8 sample files), deploy scripts,
and the four project skills (`ipc-bns-mapper`, `legal-redline-check`, `lexdiff-gcp-deploy`, `lexdiff-test-and-eval`).

## Google's official Agent Skills

| Skill | Source | Installed on |
|---|---|---|
| Cloud Run (`cloud-run-basics`) | https://github.com/google/skills (skills/cloud/cloud-run-basics) | 20 Nov 2026 |
| BigQuery (`bigquery-basics`) | https://github.com/google/skills (skills/cloud/bigquery-basics) | 20 Nov 2026 |
| Gemini API (`gemini-api`) | https://github.com/google/skills (skills/ai/gemini-api) & Antigravity official | 20 Nov 2026 |

## Tasks

| Date / time (IST) | Task | Skills used | What changed | Verified by |
|---|---|---|---|---|
| 20 Nov 2026 15:10 | Install official Google Agent Skills | built-in skills/plugins | Added cloud-run-basics, bigquery-basics, and gemini-api to .agents/skills/ | Validated YAML frontmatter; 73 pytest passing; ruff clean |
| 20 Nov 2026 (evening) | Deploy to Google Cloud (Claude Code) | lexdiff-gcp-deploy, cloud-run-basics, bigquery-basics | BigQuery loaded (16 rows); Cloud Run service `lexdiff` live in asia-south1; `.gcloudignore` keeps `.env` out of uploads | deploy.sh health check: law_source bigquery, gemini_configured true |
| 20 Nov 2026 (evening) | Live-audit fixes (Claude Code) | legal-redline-check, lexdiff-test-and-eval, ipc-bns-mapper | SVG icons replace glyphs; comparator data from linked sources with per-direction checklists; Needs-review previews (UI + .docx); drawer source link and layout; in-place reference rewriting; verifier now requires the engine's target; richer summaries for 6 rows | 83 pytest passing, ruff clean, fallback eval 100% on 8 files; previews re-checked on live-Gemini sentences |
| 20 Nov 2026 (evening) | UI redesign from review (Claude Code) | lexdiff-test-and-eval, lexdiff-gcp-deploy | Fonts and tokens, sticky header + health pill, upload hero with static sample cards, KPI strip, filterable table, split-pane inspector, diff cards, sticky export bar, trace pills, comparator matrix. Not done: 41-row 'verified' data (file missing), model switch to 2.5 (key is the cause), structured Gemini blocks (untestable while key is down), burden-of-proof row (no sourced data) | 83 pytest, ruff clean, production build, server-side render smoke test of every view with real API data (no runtime errors, no raw glyphs) |
| 20 Nov 2026 (evening) | Release-readiness review (Claude Code) | lexdiff-test-and-eval, lexdiff-gcp-deploy | Key-level Gemini errors (401/402/403) stop the model chain and skip Gemini for 60 s; README evidence map (later moved to the private documentation) and How-it-was-built; technical doc UI section and Needs-review previews | 85 pytest, ruff clean, live redeploy checks |
| 20 Nov 2026 (evening) | Precedent Impact feature (Claude Code) | legal-redline-check, lexdiff-test-and-eval, lexdiff-gcp-deploy | `data/judgments.json` (owner-verified), writ2 sample, deterministic matcher, `lookup_judgment` tool + Gemini brief with deterministic fallback, citation verifier, `/api/judgments`, `/api/precedents/impact`, export sections, Scanner alert and Precedent Impact tab | 93 pytest, ruff clean, build, server-side render of the new views with real data, live checks |
| 20 Nov 2026 22:29 | Rename, download naming, UI review (Claude Code) | lexdiff-test-and-eval, lexdiff-gcp-deploy | "Jurisdiction Comparator" everywhere; report files named LexDiff_<Type>_<Source>_<date>_<time>.docx (IST) by the server; researched Clearbrief, SCC Online AI Pro, CoCounsel, Harvey, CaseMine, Jhana, Lucio and applied: citation-in-context quote, Accept all verified, accepted/kept/undecided counts, staged scan progress, trust strip, review summary in the .docx, scrollable tabs | 95 pytest, ruff clean, build, render checks, live checks |
