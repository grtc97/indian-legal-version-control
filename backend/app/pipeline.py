"""The LexDiff pipeline: extract -> assess -> redline -> verify, with caching.

Every step is recorded in `audit_trace` (model, tool calls, data source, status,
latency) so the UI can show a live Pipeline Trace.
"""
from __future__ import annotations

import logging
from time import perf_counter

from . import cache, goodlaw
from .applicability import assess_case
from .audit import timed_step
from .data_store import OLD_CRIMINAL_CODES, get_index, normalize_act
from .extract import document_text, extract
from .models import AnalysisResult, Assessment, ExtractedCase, Redline, Status, TraceStep
from .precedent_engine import match_precedents
from .redline import draft_redlines, preview_redlines
from .verify import verify_all

log = logging.getLogger(__name__)


def case_warnings(case: ExtractedCase, assessments: list[Assessment], redlines: list[Redline]) -> list[str]:
    """Plain-language warnings shown above the results, so nothing fails silently."""
    out: list[str] = []
    if not case.citations:
        out.append("No statutory citations were found. If this is a scanned PDF, upload a text-based PDF or .docx.")
    criminal = any(normalize_act(c.act) in OLD_CRIMINAL_CODES for c in case.citations)
    missing = [label for label, value in (("offence date", case.offence_date), ("FIR date", case.fir_date),
                                          ("filing date", case.filing_date)) if value is None]
    if criminal and missing:
        out.append(f"Not found in the document: {', '.join(missing)}. Citations that depend on it are "
                   "marked Needs review.")
    if dead := [f"{a.act} {a.section}" for a in assessments
                if a.status in (Status.STRUCK_DOWN, Status.NOT_IN_FORCE) or a.court_label == Status.STRUCK_DOWN.value]:
        out.append(f"{', '.join(dead)}: struck down or not in force. Do not rely on it until you have checked.")
    if review := sum(a.status == Status.NEEDS_REVIEW for a in assessments):
        out.append(f"{review} citation(s) need your review before filing; see the reasons below.")
    if unverified := sum(not r.verified for r in redlines):
        out.append(f"{unverified} suggested change(s) could not be verified against the law data; check them first.")
    return out


def with_review_previews(result: AnalysisResult) -> AnalysisResult:
    """Attach verified 'if the court applies the new code' wording for Needs-review citations.

    Recomputed on every response (cheap, deterministic), so cached results always carry current previews.
    """
    drafts = preview_redlines(result.case, result.assessments)
    previews = verify_all(drafts, result.assessments, get_index(), statuses=(Status.NEEDS_REVIEW,))
    return result.model_copy(update={"review_previews": previews})


def _cached_result(hit: AnalysisResult, lookup_ms: int) -> AnalysisResult:
    """Prefix the original trace with a cache-hit step so the UI is honest about it."""
    cache_step = TraceStep(step="Cache", source="cache", latency_ms=lookup_ms,
                           detail="Hit by file hash; the AI steps below are from the original live run")
    # Law data is loaded for every response (previews, alerts, verification), so report the source in use now,
    # not the one on the machine where the cached result was produced.
    index = get_index()
    current = TraceStep(step="Law data", source=index.source, status="ok" if index.source == "bigquery" else "fallback",
                        detail=f"{len(index.events)} law events loaded in memory (for this response)")
    steps = [current if st.step == "Law data" else st for st in hit.audit_trace]
    return hit.model_copy(update={"audit_trace": [cache_step, *steps], "total_latency_ms": lookup_ms})


def with_precedent_alerts(result: AnalysisResult, filename: str, data: bytes) -> AnalysisResult:
    """Attach what the courts say (deterministic, recomputed per response): binding orders the document does not reflect yet, and
    cited judgments that a later court has overruled, stayed or changed."""
    case, update = result.case, {}
    try:
        text = document_text(filename, data)
        update["precedent_alerts"] = match_precedents(case, text)
        update["authorities"] = goodlaw.check_text(text, case.state, case.filing_date)
    except Exception:  # noqa: BLE001 - an add-on must not fail the analysis, but the user must know it did not run
        log.exception("Judgment checks failed for %s", filename)
        update["warnings"] = [*result.warnings, "The cited judgments could not be checked. Check them yourself."]
    return result.model_copy(update=update)


def _with_current_answers(hit: AnalysisResult) -> AnalysisResult | None:
    """A cached result with today's rules and sign-offs; None if the outcome changed, so the document must be run again."""
    now = assess_case(hit.case, get_index())
    if [(a.act, a.section, a.status) for a in now] != [(a.act, a.section, a.status) for a in hit.assessments]:
        return None
    return hit.model_copy(update={"assessments": now})


def analyze(filename: str, data: bytes, use_cache: bool = True) -> AnalysisResult:
    start = perf_counter()
    key = cache.key_for(data)
    if use_cache and (hit := cache.get(key)) and (hit := _with_current_answers(hit)):
        log.info("Cache hit for %s", filename)
        return with_precedent_alerts(with_review_previews(_cached_result(hit, int((perf_counter() - start) * 1000))), filename, data)

    steps: list[TraceStep] = []
    with timed_step(steps, "Law data") as s:
        index = get_index()
        s.source, s.detail = index.source, f"{len(index.events)} law events loaded in memory"
        if index.source != "bigquery":
            s.status = "fallback"  # bundled CSV (local dev, or BigQuery unreachable)
    trace: list[str] = [f"Law data: {index.source} ({len(index.events)} law events)"]

    with timed_step(steps, "Extract", detail="Structured output (response_schema)") as s:
        case = extract(filename, data, trace, s)
        s.detail += f" · {len(case.citations)} citation(s) found"

    with timed_step(steps, "Applicability Engine", model=None, source=index.source) as s:
        assessments = assess_case(case, index)
        review = sum(a.status == Status.NEEDS_REVIEW for a in assessments)
        s.detail = (f"Deterministic rules (1 July 2024 transition, BNSS s.531) · "
                    f"{len(assessments)} decision(s), {review} need lawyer review")
    trace.append("Applicability Engine: deterministic rules (BNSS s.531, transition date 1 July 2024)")

    with timed_step(steps, "Redlines (function calling)") as s:
        drafted = draft_redlines(case, assessments, trace, s)

    with timed_step(steps, "Verifier", source=index.source) as s:
        redlines = verify_all(drafted, assessments, index)
        passed = sum(r.verified for r in redlines)
        dropped = len(drafted) - len(redlines)
        s.detail = f"{passed}/{len(redlines)} redline(s) verified against the law data" + (
            f" · {dropped} dropped (not requested by the engine)" if dropped else "")
        if passed < len(redlines):
            s.status = "flagged"
    trace.append(f"Verifier: {passed}/{len(redlines)} redlines verified")

    result = AnalysisResult(case=case, assessments=assessments, redlines=redlines, model_trace=trace,
                            audit_trace=steps, total_latency_ms=int((perf_counter() - start) * 1000),
                            warnings=case_warnings(case, assessments, redlines))
    # Degraded = a Gemini step fell back to deterministic code (model is None). A Pro -> Flash
    # fallback is still a real Gemini answer, and CSV law data is identical to BigQuery.
    degraded = any(st.status == "fallback" and st.model is None and st.step != "Law data" for st in steps)
    if use_cache and not degraded:  # never cache a degraded (no-Gemini) result
        cache.put(key, result)
    return with_precedent_alerts(with_review_previews(result), filename, data)
