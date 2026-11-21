# LexDiff: project brief for coding agents (read this first)

This file is the single source of truth for any coding agent on this repo: Google Antigravity reads `AGENTS.md`
automatically, and `CLAUDE.md` imports it. Edit this file, not copies of it. Coding standards are in
`.agents/rules/coding-standards.md`; task-specific know-how is in the Agent Skills under `.agents/skills/`.

**One-liner:** Git for Indian law. AI-powered version control that keeps lawyers' case documents up to date with
amendments, new Acts and jurisdiction-wise legal differences.

**Context:** solo product for practising advocates, law firms and the wider legal fraternity, who would pay for it, so
UI, accuracy and performance must be professional grade.

**Quality goals (weights used to prioritise work):**

| Goal | Weight |
|---|---|
| Working product and implementation | 30% |
| Architecture and engineering quality | 20% |
| Depth of Google AI integration | 20% |
| Fit between the legal problem and the solution | 15% |
| UX, usability and accessibility | 10% |
| Innovation and differentiation | 5% |

Priorities: **working end-to-end on the live URL > code quality + tests > Google AI depth > polish.**
Trade-off rule: **accuracy first** (legal correctness), keep latency acceptable through caching, not weaker checks.

**Platform requirements:**
- Built with Google AI and deployed on Google Cloud (both mandatory).
- Development tools: **Google AI Studio, Google Antigravity, Google Agent Skills**.
- Google models available include Gemini, Gemini Omni, Nano Banana, Gemini Live, Lyria, Gemma. What LexDiff uses: Gemini
  (extraction, function calling, drafting, explanations), AI Studio (prompts), Antigravity + Agent Skills (development, see
  below), Cloud Run + Firebase Hosting + BigQuery + Secret Manager + Cloud Build (deploy). Gemini Live and Gemma are roadmap only. Nano
  Banana, Lyria and Gemini Omni don't fit the core legal flow; do not add them just to tick a box unless the owner asks.
- Reviewers (people or automated tools) read the repo: code, comments and docs must make plain how each quality goal is met.
- **Public files describe LexDiff only as a product:** no references to where or why it was built. The app keeps the name LexDiff.
  `README.md` is a short portfolio-style summary whose title, "LexDiff: Indian Legal Version Control", is the only
  "LexDiff" in any readme file (`backend/readme-backend.md` and `frontend/readme-frontend.md` don't name it); no live
  links (owner's decision, 20 Nov 2026).

---

## Status (updated 21 Nov 2026)

| Area | State |
|---|---|
| Case File Updater (extract → engine → redlines → verifier → accept/reject → .docx) | Built, tested |
| Law Diff Explainer (drawer + Gemini explanation, cached) | Built, tested |
| Jurisdiction Comparator (deterministic table + Gemini drafting-impact note) | Built; data rewritten 20 Nov from linked sources (no placeholders), separate drafting checklist per direction |
| How it works page + live Pipeline Trace per scan | Built |
| UI design (20 Nov, late) | Legal-SaaS redesign live: serif/sans/mono type, navy + semantic palette, sticky header with health pill, upload hero, KPI strip, split-pane Law Diff inspector, diff cards, comparator matrix |
| Tests | 99 pytest tests passing; `ruff check` clean |
| Evaluation | Fallback mode 100% on all 8 sample files. **Live (20 Nov, night): 100% facts, citations, statuses, mappings; 18/20 redlines verified (2 flagged); 0 fallbacks; median 19 s** |
| Seed cache for instant demo | All 5 samples cached from live Gemini (CACHE_VERSION v6) and validated against `eval/expected.json` |
| Deploy (Cloud Run + BigQuery + Secret Manager) | **Live** at https://lexdiff.web.app (Firebase Hosting site `lexdiff`, rewrites every path to Cloud Run; 21 Nov). Direct Cloud Run URL https://lexdiff-194067346917.asia-south1.run.app stays live (asia-south1, project lex-project-515310). Health check passing on both |
| Gemini key | New paid-tier AI Studio key (20 Nov, night) works: gemini-3.8/3.6/3.5-flash answer; stored as Secret Manager `gemini-api-key` v3. `gemini-3.1-pro-preview` is 404 for this key. `gemini-4-neon` answers but timed out on drafting (case2 102 s), so drafting stays on gemini-3.8-flash. Do not switch to Vertex AI |
| Agentic build log | Started 20 Nov: `docs/agentic-build-log.md` (one line per Antigravity task) |
| Google's official Agent Skills (Cloud Run, BigQuery, Gemini API) | Installed in `.agents/skills/` (`cloud-run-basics`, `bigquery-basics`, `gemini-api`) |
| UI checked in a real browser | Headless Chromium walk-through (21 Nov) of every view at 360 px, 390 px and 1280 px on both live URLs: no sideways page scroll, no JS errors. Not yet checked on a physical phone or with a screen reader |

**Open items, in priority order** (each is an Antigravity task; skills to load in brackets):
1. [DONE 20 Nov] Install Google's official Agent Skills for Cloud Run, BigQuery and the Gemini API from an official Google source (recorded in build log).
2. [DONE 20 Nov] Gemini check and seed cache: `python -m scripts.check_gemini --ping`, then `python -m scripts.warm_cache`;
   commit `data/seed_cache/`. Paid calls: ask first. [lexdiff-test-and-eval, lexdiff-gcp-deploy, Google Gemini API skill]
3. [DONE 20 Nov] Deploy to Google Cloud; public URL https://lexdiff.web.app (not in `README.md`, owner's decision).
   Redeploy after every change with `deploy.sh`, then re-warm the in-memory caches.
4. [MOSTLY DONE 21 Nov] Browser check of the UI on the live URL: headless Chromium walk-through of every view at
   360/390/1280 px, phone layout fixed. Still open: a physical phone, a keyboard-only pass and a screen reader.
   [lexdiff-test-and-eval]
5. [DONE 20 Nov] `python -m eval.run_eval --mode live`; record the numbers in `documentation.md` §6 (private).
   [lexdiff-test-and-eval]
6. [Changed 20 Nov] README is a short portfolio summary (owner's choice). The per-goal evidence map, architecture and
   evaluation live in `documentation.md` (private, merged from the former technical doc).
7. Lawyer verification: every `data/laws.csv` row (`verified=false` except Constitution rows); the comparator facts in
   `data/state_comparator.json` against the official gazettes (built from PRS, Indian Kanoon, LegitQuest and India
   Code links); the High Court positions quoted in `_S531_SPLIT` in `applicability.py`.
   The agent may prepare checklists and sources but must not set `verified=true`. [ipc-bns-mapper, legal-redline-check]
8. [DONE 20 Nov] Slow Gemini drafting: default thinking caused 504s; drafting now uses `LEXDIFF_DRAFTING_THINKING=low`
   (11–17 s). Gemini output shapes (string vs list, missing fields) are accepted leniently. Precedent brief runs on Gemini
   with `lookup_judgment()` calls. Drafting model stays gemini-3.8-flash (gemini-4-neon: ~2x slower).
9. Optional: `liquor1` sample document (listed below, not in `samples/` yet); one stretch feature only if all green by 22:00.

---

## Agentic development (Google Antigravity + Google Agent Skills)

LexDiff is built with Antigravity and Agent Skills, and *how* it is built is part of its engineering record. Every task follows this loop:

1. **Skills first.** Before planning, load the matching skill(s) and name them in the plan:

   | Task | Skill(s) |
   |---|---|
   | Edit law data rows / add an Act | `ipc-bns-mapper` |
   | Change legal rules, prompts, verifier | `legal-redline-check` |
   | Tests, evaluation, Gemini model checks | `lexdiff-test-and-eval` |
   | Google Cloud setup, BigQuery load, deploy | `lexdiff-gcp-deploy` + Google's Cloud Run / BigQuery skills |
   | Gemini API usage (models, function calling, structured output) | Google's Gemini API skill |

2. **Plan → implement → verify → walkthrough.** Use Planning mode for anything beyond a one-line fix. Verify with
   `pytest`, `ruff check .`, `eval.run_eval` and, for UI changes, the browser agent (keep screenshots). The walkthrough
   states what was verified and how.
3. **Turn repeatable work into skills.** If a task repeats or encodes project knowledge (demo check, adding a sample
   case, model check, release check), write `.agents/skills/<name>/SKILL.md` (frontmatter `description` required;
   bundle scripts in the skill folder if useful) and mention it in the build log.
4. **Log it.** After each task, append one row to `docs/agentic-build-log.md`: date/time, task, skills used, what
   changed, how it was verified. Keep it factual; never invent entries.
5. **Third-party skills:** Google's official skills only, from an official Google source, installed after the owner
   approves. Record the source.

---

## Features (locked scope)

1. **Case File Updater (MUST; named Impact Scanner until 21 Nov)**: upload PDF/DOCX/TXT or click a sample → Gemini extracts citations + dates → deterministic
   Applicability Engine assigns a status per citation → Gemini drafts cited redlines (function calling, one batched call)
   → verifier → Accept/Reject per redline → `.docx` redline report (new document; original layout not preserved).
   Status chips: `Valid` · `Renumbered` · `Changed` · `Repealed / no equivalent` · `Old law still applies` · `Needs review`
2. **Law Diff Explainer (MUST)**: click a citation → old vs new provision side by side + plain-language explanation
   (punishment, bail, cognizability, procedure) + source.
3. **Jurisdiction Comparator (SHOULD)**: liquor offence, Bihar vs UP: hand-verified table with Bihar 2016 → 2018 → 2022
   versions + a cached Gemini "Drafting Impact Summary" grounded only on the two state records.
4. **How it works (SHOULD)**: pipeline + Google service behind each step; every scan also shows a live Pipeline Trace.
5. **Precedent Impact (added 20 Nov, owner's request)**: `data/judgments.json` (owner-verified records) → deterministic
   matcher (`precedent_engine.py`: subject triggers, filed before the decision, binding force: SC = Art. 141, same-state HC =
   binding, other HC = persuasive) → brief (`precedent_brief.py`: Gemini + `lookup_judgment()` tool, deterministic fallback)
   → citation verifier (unknown case names, reporter citations or case numbers block the card). Case File Updater alert + tab.
   Never add judgment facts that are not in `judgments.json`.

**Stretch (only when every core feature is green):** "Simulate Gazette notification".
**Roadmap only (do not build):** live eGazette/judgment monitoring, Gemma on-prem, Gemini Live voice, logins,
multi-firm, regional languages, laws beyond the demo set.

## Sample cases (synthetic, no real client data)

| ID | Document | Key dates | Expected result |
|---|---|---|---|
| case1 | Anticipatory bail, Pune (CrPC 438, 41A, 439; IPC 420, 406, 120B) | offence 10 Oct 2023 · FIR 14 Nov 2023 · filed 14 Aug 2024 | IPC → Old law still applies. CrPC 438/41A/439 → Needs review (FIR pending before 1 Jul 2024; HCs differ; Bombay HC binding in Maharashtra) |
| case1b | Same, only FIR changed | offence 10 Oct 2023 · FIR 20 Aug 2024 · filed 5 Sep 2024 | IPC → Old law still applies. CrPC 438 → BNSS 482, 439 → 483, 41A → BNSS 35(3) |
| case2 | Quashing petition, Bombay HC (CrPC 482, 154; IPC 379, 506, 377) | offence 18 Aug 2024 · FIR 20 Aug 2024 · filed 10 Oct 2024 | CrPC 482 → BNSS 528, 154 → 173, IPC 379 → BNS 303(2), 506 → 351(2), 377 → Repealed / no equivalent |
| writ1 | Civil writ, Art. 226, university re-entry | filed 8 Nov 2024 | UGC 2015 span guidelines → Changed (CCFUP 2022); UGC Grievance Regs 2019 → Changed (2023 Regs); Art. 226 / 14 → Valid |
| writ2 | Bombay HC writ, LL.B. attendance detention, filed 12 Jun 2026 | before SC order of 21 Jul 2026 | Precedent alert: *Prakruthi Jain v. BCI* = BINDING_ART_141; Delhi HC *Sushant Rohilla* = persuasive only; Bombay HC *Gursal* (10 Aug 2026) as confirmation |
| liquor1 | Bihar liquor bail (not built yet) | — | Would feed the comparator |

Ground truth for these lives in `backend/eval/expected.json`. **Demo moment:** case1 then case1b, same facts, one date
changes, the legal answer changes.

---

## Data: `data/laws.csv` → BigQuery `lexdiff.law_versions`

16 columns, kept identical in `laws.csv`, `deploy/load_bigquery.sh` and `LawRow` (`data_store.py`):
`old_act, old_section, new_act, new_section, law_type (substantive|procedural|evidence|regulation|constitutional),
jurisdiction (IN|MH|BR|UP), effective_from, effective_to, change_category (Valid|Renumbered|Changed|Repealed),
offence_title, old_summary, new_summary, key_delta, source_citation, source_url, verified`.
Rules for editing rows: skill `ipc-bns-mapper`. Loaded once at startup into memory; **CSV fallback** if BigQuery fails.

## Applicability Engine (`backend/app/applicability.py`): deterministic; Gemini never decides

- **Substantive (IPC→BNS):** offence before 1 Jul 2024 → IPC (Art. 20(1)), even if FIR/filing is later.
- **Procedural (CrPC→BNSS), BNSS s.531(2)(a):** filed before 1 Jul 2024 → CrPC; FIR pending before + application after
  → **Needs review** (HCs differ; binding HC for the state shown); nothing pending before → BNSS.
- **Evidence (IEA→BSA):** same pattern. **Regulations:** compare document date with the superseding instrument's date.
- **Missing dates → Needs review with a reason** (also for BNS/BNSS cited without the deciding date). Never guess.
- Every status carries `reason`, `confidence`, `sources`. Rules and required tests: skill `legal-redline-check`.

## Google AI usage (20% weight: depth, not breadth)

- **Extraction:** Gemini Flash + strict `response_schema` (`ExtractedCase`); PDFs sent natively, DOCX as text.
- **Function calling:** redlines in ONE batched call per document; Gemini must call `lookup_section(act, section)`
  (backed by the in-memory BigQuery data) for every provision; turn limit scales with citation count.
- **Verifier (`verify.py`):** parses every reference style (`Section 528 of the BNSS`, `Sections 303(2) and 351(2) of the
  BNS`, `Section 438 or Section 439 of the …`, `BNS 318(4)`, `u/s 438 Cr.P.C.`, headings in capitals); unknown sections,
  disagreement with the engine, or **not citing the engine's target** → flagged, not verified.
- **Needs-review previews:** for contested citations the engine changes nothing; `review_previews` shows the verified
  new-code wording "if your court applies the BNSS" (deterministic, in-place rewrite of the lawyer's sentence).
- **Model routing:** `LEXDIFF_MODEL_EXTRACT`, `LEXDIFF_MODEL_REASON`, and a comma-separated `LEXDIFF_MODEL_FALLBACK`
  chain, with a per-call time budget and short SDK retries (`gemini_client.py`). A free-tier key has no Pro model,
  so drafting defaults to Flash; check what a key can use with `python -m scripts.check_gemini`.
- **Audit trace (`audit.py`):** per step: model, tool calls, data source, status, latency, tokens; shown in the UI.
- **Caching:** results by file hash + model IDs + `CACHE_VERSION`; runtime cache + bundled seed cache
  (`data/seed_cache/`); explanations and comparator notes cached in memory. Degraded results are never cached.
- **Dev tools:** Google AI Studio (prompts in `prompts.py`), Google Antigravity, Google Agent Skills (`.agents/skills/`).

---

## Stack, layout, commands

- Backend: Python 3.12 + FastAPI. Frontend: React 19 + Vite + Tailwind (web), built and served by FastAPI (one container).
- Cloud Run + BigQuery in asia-south1 (Mumbai), Secret Manager for the key, Cloud Build; Firebase Hosting gives the short
  URL lexdiff.web.app (60 s limit per forwarded request; Cloud Run's own URL allows 120 s). Say "app and data stored in
  Mumbai", not "all data stays in India" (Gemini runs on Google's global endpoint).

```
lex1/
  AGENTS.md            this brief (CLAUDE.md imports it)
  README.md            short public summary (title is the only "LexDiff" in any readme; no links)
  documentation.md     PRIVATE, gitignored: full technical doc + costs, rationale, runbook, warnings
  requirements.txt     backend runtime deps (Dockerfile uses it)
  backend/             app/ (FastAPI + pipeline), tests/, eval/ (accuracy + latency), scripts/ (check_gemini, warm_cache)
                       requirements-backend.txt (dev/test extras), readme-backend.md (module map)
  frontend/            React app (package.json), readme-frontend.md
  data/                laws.csv, state_comparator.json, seed_cache/
  samples/             synthetic case documents (PDF + DOCX)
  deploy/              setup_gcp.sh, load_bigquery.sh, deploy.sh (with health check), setup_hosting.sh (lexdiff.web.app)
  firebase.json        Firebase Hosting config: every path rewritten to the Cloud Run service
  docs/                agentic-build-log.md (one row per Antigravity task)
  .agents/             rules/ (coding standards), skills/ (Agent Skills)
```

Run from `backend/` (reuse the existing Python env; ask before creating one or installing anything):

```bash
pytest                                   # unit + API tests (Gemini stubbed, free)
ruff check .                             # lint
python -m eval.run_eval --mode fallback  # accuracy/latency without Gemini (free)
python -m eval.run_eval --mode live      # with Gemini (small cost)
uvicorn app.main:app --reload --port 8080
```

Frontend: `cd frontend && npm install && npm run dev` (proxies `/api` to :8080) or `npm run build` (served by FastAPI).

## UX & accessibility (10%)

Status = icon + text (never colour alone) · labelled buttons · keyboard-usable (drawer: focus moves in, Esc closes,
focus returns) · visible loading states · friendly errors and warnings · disclaimer "Drafting assistance, not legal advice."

## Working rules for the coding agent

- Follow `.agents/rules/coding-standards.md` (function-first Python, logging, fallbacks, tests; ask before env/installs).
- **Never commit or push.** The owner does git. Suggest small, clear commits.
- No secrets in code: `.env` locally (loaded by `config.py`), Secret Manager on Cloud Run; commit `.env.example` only.
- Every bug fix gets a regression test. Run `pytest` and `ruff check .` before handing back.
- Ask before paid Gemini calls and before any `gcloud` / deploy command.
- When a task is done: update **Status** and **Open items** above, and append a row to `docs/agentic-build-log.md`.
- Changing prompts, models, law data or the result schema → bump `CACHE_VERSION` (`cache.py`) and re-run `warm_cache`.
- `.docx` export: red strikethrough (old), green underline (new), cited sources, separate **Needs Lawyer Review** section.
- Deploy defaults: `--memory=1Gi --timeout=120 --min-instances=1`; when the live demo period ends, set `--min-instances 0`.
