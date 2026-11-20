---
trigger: always_on
description: Owner's coding and workflow standards for LexDiff. Apply to every change in this repository.
---

# Coding and workflow standards

## Questions first; implement only when asked
- Treat a message as a question unless it explicitly asks for implementation ("implement", "fix", "add", "update",
  "create", "delete", "do it", or a clear yes to an offer). For a question: research, explain, recommend, then stop.
- While answering a question, change nothing: no file edits, builds, deploys, installs, config changes or commits.
- Never run anything that costs money or changes external state (paid API calls, cloud resources) without asking.
- Problems found while answering are reported, not fixed. "Give me instructions" means written steps only.
- When unsure whether it is a question or a request, treat it as a question and ask whether to implement.

## Code quality (Python first; the same spirit everywhere)
- Use the `logging` module (never bare `print` in app code), exception handling and sensible fallbacks.
  Nothing may fail silently or crash the demo.
- Small, reusable, well-named functions over inline or duplicated logic; separate I/O, logic and config;
  docstrings where the intent is not obvious; avoid deep nesting.
- Tests with `pytest` for every behaviour change; every bug fix gets a regression test. Tests must never call paid
  APIs (Gemini is stubbed in `backend/tests/conftest.py`).
- Run `pytest` and `ruff check .` in `backend/` before handing work back.
- Frontend: deliberate colour palette and accessible UI (status by icon + text, labelled controls, keyboard support).
  This frontend is for the web.

## Environments and dependencies
- Never create a Python virtual environment without asking; reuse the existing one.
- Ask before installing or downloading any library, tool or model (pip, npm, apt, checkpoints).

## Documentation
- `README.md` is public: problem, architecture, models, evaluation, deployment, how to run. No PII: no absolute
  local paths, emails, names or contact details; use placeholders.
- `documentation.md` is private and must stay in `.gitignore`: detailed components, why each tool was chosen, token and
  cloud cost estimates, use cases, run → deploy → production steps, warnings and limitations.

## Project structure
- Root: `README.md`, `documentation.md`, `requirements.txt` (shared runtime deps), `frontend/`, `backend/`.
- Component extras live in their folder: `backend/requirements-backend.txt`, `backend/readme-backend.md`,
  `frontend/readme-frontend.md` (frontend dependencies are in `frontend/package.json`).

## Git
- Never run `git commit` or `git push`; the owner does git. Read-only commands (`git status`, `git diff`) are fine.
- Never add an AI tool as a contributor or co-author.

## Trade-offs
- For significant decisions, state the accuracy / latency / cost trade-off. LexDiff's standing choice is
  **accuracy first**, with caching to keep the demo fast.
