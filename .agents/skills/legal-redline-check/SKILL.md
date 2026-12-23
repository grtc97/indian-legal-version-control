---
name: legal-redline-check
description: Use when changing the Applicability Engine, the redline prompts, or anything that decides which law applies to a case. Encodes the BNSS s.531 transition rules and the tests that must keep passing.
---

# Legal redline check

## Rules the engine must follow (backend/app/applicability.py)
- Transition date: **1 July 2024**.
- **Substantive (IPC→BNS):** the offence date decides. Offence before 1 July 2024 → IPC still applies, even if the FIR or filing is later (Art. 20(1); Allahabad HC). Never suggest swapping IPC for BNS for such offences.
- **Offence across 1 July 2024** (a range, a continuing offence or several incidents; `offence_date` = earliest,
  `offence_end_date` = latest) → **Needs review** for IPC and BNS citations. Never decide it on the first date alone.
  Exception: when the document ties **every** incident to its own section, each penal charge follows its own date (a citation's
  `offence_date`). Gemini proposes the ties; `confirm_charge_dates` drops any the text does not bear out. Unclear → Needs review.
- **Procedural (CrPC→BNSS), BNSS s.531(2)(a):**
  - filed before 1 July 2024 → CrPC continues;
  - FIR pending before 1 July 2024 + fresh application after → **Needs review** (High Courts differ; show the binding High Court for the state);
  - nothing pending before 1 July 2024 → BNSS.
- Missing dates → **Needs review**, never a guess. This includes a BNS/BNSS/BSA citation whose deciding date
  (offence date for BNS; FIR or filing date for BNSS/BSA) is missing, and a procedural citation with neither FIR
  nor offence date.
- A new-code citation for facts before 1 July 2024 → **Needs review** (the old code may still apply).
- A BNS/BNSS/BSA section that is not in the data → **Needs review**, never Valid: it may not exist or not be in force.
- Gemini explains and drafts; it never overrides an engine decision.

After the text in force is decided, `assess_citation` applies the section's other events in this order:
- **Amendments and ordinances:** the version in force on the deciding date; offence dates on both sides → Needs review.
- **State changes:** only for a case in that state. Unverified, contested or state not found → Needs review.
- **Court events:** reach back to the beginning unless the court limited them (`from_judgment`). The Supreme Court and the
  case's own High Court bind; another High Court's strike-down or stay → Needs review. Unverified → Needs review.
  They are ignored once the cited text has been replaced for these facts (e.g. IPC 377 for an offence after 1 July 2024).
- **Lighter new penalty:** a note only; it never changes the status.

## Redline rules
- Gemini must call `lookup_section` for every provision before drafting.
- Keep the lawyer's sentence; change only the statutory reference and wording the law change requires.
- Every redline passes `verify.py`; anything citing a section not in the data is flagged, a redline whose target
  differs from the engine's mapping is flagged, and a "replacement" for a repealed provision is flagged.
  The parser must understand every citation style (see `tests/test_verifier_formats.py`); extend it with a test
  whenever a new style appears in Gemini output. A redline must also cite the engine's target (e.g. BNSS 482 for
  CrPC 438): citing some other known section is never "verified".
- Template redlines and Needs-review previews rewrite references in place (`rewrite_references` in `redline.py`):
  keep the lawyer's sentence, the original conjunction ("or" stays "or") and capitals in headings. Test new
  sentence shapes with real Gemini-extracted context, not only the regex fallback's short context.
- `_S531_SPLIT` in `applicability.py` quotes which High Courts held what. It is legal content: change it only from a
  verified source and keep the binding/persuasive distinction.

## Judgments that are no longer good law (data/treatments.json)
- Add a record only after reading the operative words in the later court's own judgment. State exactly what was overruled: most
  are "in part". Leave `verified` false; a lawyer signs it off in the Review screen.
- `names` must be distinctive (`Salauddin Abdulsamad`); for common names use the full title (`Rajesh Sharma v. State of U.P.`).
- Never tell the user a judgment is good law. Finding no record means only that LexDiff has no record.

## Required tests (backend/tests)
- `test_one_date_changes_the_answer` (case1 vs case1b) must pass.
- Add a test for every new rule before changing the engine. Run `pytest` before every commit.
- `python -m eval.run_eval --mode fallback` must stay at 100% on all samples.
- Changing prompts or rules that affect output → bump `CACHE_VERSION` in `cache.py` and re-run `scripts.warm_cache`.
