"""Precedent Impact brief: petition redlines and next-hearing arguments for a matched higher-court order.

Primary path: Gemini (reasoning model, Flash fallback chain) with function calling to `lookup_judgment`,
grounded only on the judgment records and the petition text. Fallback: a deterministic brief written
from the same records. Either way, a programmatic verifier checks every case name, reporter citation
and case number against data/judgments.json and blocks cards that cite anything else.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from time import perf_counter

from .audit import timed_step
from .config import settings
from .data_store import find_judgment, load_judgments
from .gemini_client import drafting_thinking, fallback_reason
from .models import DocumentUpdate, ExtractedCase, HearingArgument, PrecedentBriefDraft, PrecedentImpact, PrecedentMatch, TraceStep
from .precedent_engine import PERSUASIVE_ONLY, judgment_ref, match_precedents
from .prompts import PRECEDENT_SYSTEM

log = logging.getLogger(__name__)
_IMPACT_CACHE: dict[str, PrecedentImpact] = {}  # only results Gemini actually wrote


class NoPrecedentMatch(LookupError):
    """The document does not trigger the requested (or any) judgment."""


# ---------------- Gemini tool ----------------

def lookup_judgment(judgment_id: str) -> dict:
    """Look up a verified higher-court judgment in LexDiff's judgment records.

    Args:
        judgment_id: The record id, e.g. "sc_prakruthi_jain_2026" or "bom_aniruddha_gursal_2026".

    Returns:
        A dict with found (bool) and, when found: case title, case number, citation, court, bench,
        decision date, binding scope, holding summary, background timeline and source URL.
    """
    j = find_judgment(judgment_id)
    if j is None:
        return {"found": False, "judgment_id": judgment_id, "message": "Not in LexDiff's verified judgment records."}
    keep = ("id", "case_title", "case_number", "citation", "court", "bench", "decision_date", "binding_scope",
            "affected_topic", "holding_summary", "background_timeline", "applied_precedent_id", "source_url")
    return {"found": True, **{k: j.get(k) for k in keep}}


# ---------------- verifier ----------------

_VS = re.compile(r"\b([A-Z][\w.&']*(?:\s+(?:[A-Z][\w.&']*|&|of|and)){0,8})\s+v(?:s)?\.\s+([A-Z][\w.&']*)")
_IN_RE = re.compile(r"\bIn Re:?\s+([A-Z][^,.;()]*)")
_REPORTER = re.compile(r"\b(?:19|20)\d{2}\s+(?:SCC OnLine\s+[A-Za-z]+|SCC|SCR|LiveLaw\s*\([A-Za-z]+\)|AIR\s+[A-Za-z]+)\s+\d+")
_SCC_STYLE = re.compile(r"\((?:19|20)\d{2}\)\s*\d+\s*(?:SCC|SCR)\s*\d+")  # "(2021) 3 SCC 45": none are in the records
_CASE_NO = re.compile(r"(?:W\.P\.\s*\(C\)|Writ Petition|Civil Appeal|SLP\s*\(C\)|Interim Application)\s*No\.?\s*(\d+)\s*(?:of|/)\s*(\d{4})",
                      re.IGNORECASE)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9& ]", "", re.sub(r"\s+", " ", text.lower())).strip()


def known_authorities() -> dict[str, set]:
    """Every case name, reporter citation and case number in the judgment records."""
    names, citations, numbers = set(), set(), set()
    for j in load_judgments()["judgments"]:
        for rec in [j, *j.get("background_timeline", [])]:
            for name in [rec.get("case_title"), *rec.get("aliases", [])]:
                for part in (name or "").split("/"):
                    if part.strip():
                        names.add(_norm(part.split(" v.")[0].split(" v ")[0]))
            if rec.get("citation"):
                citations.add(_norm(rec["citation"]))
            numbers.update(_CASE_NO.findall(rec.get("case_number") or ""))
    names.discard("")
    return {"names": names, "citations": citations, "numbers": numbers}


def unknown_citations(text: str, known: dict[str, set] | None = None) -> list[str]:
    """Case citations in `text` that are not in the judgment records (possible hallucinations)."""
    known = known or known_authorities()
    unknown = []
    for m in _VS.finditer(text):
        first_party = _norm(m.group(1))
        if not any(first_party.endswith(n) or n.endswith(first_party) for n in known["names"]):
            unknown.append(m.group(0))
    for m in _IN_RE.finditer(text):
        if not any(n in _norm(m.group(0)) for n in known["names"]):
            unknown.append(m.group(0).strip())
    unknown += [c for c in _REPORTER.findall(text) if _norm(c) not in known["citations"]]
    unknown += _SCC_STYLE.findall(text)
    unknown += [m.group(0) for m in _CASE_NO.finditer(text) if (m.group(1), m.group(2)) not in known["numbers"]]
    return unknown


def _verdict(texts: list[str], known: dict[str, set]) -> tuple[bool, str]:
    bad = sorted(set(u for t in texts for u in unknown_citations(t, known)))
    return (False, "Blocked: not in the judgment records: " + "; ".join(bad)) if bad else (True, "Verified against judgment record")


def verify_brief(draft: PrecedentBriefDraft) -> PrecedentBriefDraft:
    """Tag every card verified or blocked; authority_cited must name a judgment in the records."""
    known = known_authorities()
    updates = []
    for n, u in enumerate(draft.document_updates, 1):
        if not u.title.strip():
            u = u.model_copy(update={"title": f"Petition update {n}"})
        ok, note = _verdict([u.suggested_text, u.explanation, *u.authorities], known)
        updates.append(u.model_copy(update={"verified": ok, "verification_note": note}))
    args = []
    for a in draft.next_hearing_arguments:
        ok, note = _verdict([a.argument_script, a.anticipated_objection, a.rebuttal, a.authority_cited], known)
        cites_record = any(n in _norm(a.authority_cited) for n in known["names"])
        if ok and not cites_record:
            ok, note = False, "Blocked: the cited authority is not a judgment in the records"
        args.append(a.model_copy(update={"verified": ok, "verification_note": note}))
    return draft.model_copy(update={"document_updates": updates, "next_hearing_arguments": args})


# ---------------- deterministic fallback brief ----------------

def _paragraph_with(text: str, needles: list[str]) -> str:
    for line in text.splitlines():
        if any(n.lower() in line.lower() for n in needles) and len(line.strip()) > 20:
            return line.strip()
    return ""


def template_brief(match: PrecedentMatch, text: str) -> PrecedentBriefDraft:
    """Brief written only from the judgment records and the petition's own text."""
    j = find_judgment(match.judgment_id) or {}
    title, number, decided = j.get("case_title", match.case_title), j.get("case_number", ""), match.decision_date
    when = f"{decided.day} {decided.strftime('%B %Y')}"
    sc_cite = f"{title}, {number.split(' (')[0]}, order dated {when}"
    persuasive = [a for a in match.relied_on_authorities if a.binding_status == PERSUASIVE_ONLY]
    reliance = _paragraph_with(text, [alias for a in persuasive for alias in [a.case_title.split(": ")[-1]]] or ["High Court"])
    prayer = _paragraph_with(text, ["writ of mandamus", "(a)"])
    stay = _paragraph_with(text, ["26 May 2026", "stay"])

    updates = [DocumentUpdate(
        title="Rely on the binding Supreme Court order, not the persuasive High Court judgment",
        original_text=reliance,
        suggested_text=(f"That the Hon'ble Supreme Court, by its order dated {when} in {title}, {number.split(' (')[0]}, which binds "
                        "this Hon'ble Court under Article 141 of the Constitution of India, has directed as a one-time measure that law "
                        "students whose academic session was ongoing on 3 November 2025 shall not be detained or prevented from appearing "
                        "in final examinations for the 2025–26 session solely for attendance shortage. "
                        "The Petitioners' session was ongoing on that date, and they are covered by that direction."),
        explanation=("Keep the earlier High Court judgment only as background: " + "; ".join(a.note for a in persuasive)) if persuasive
        else "The Supreme Court order is the binding authority for this relief.",
        authorities=[title])]
    if prayer:
        updates.append(DocumentUpdate(
            title="Add a prayer for supplementary examinations",
            original_text=prayer,
            suggested_text=(prayer.rstrip(";.") + f", and, in terms of the order of the Hon'ble Supreme Court dated {when} in {title}, "
                            "direct the Respondents to permit the Petitioners to take supplementary examinations for the 2025–26 session "
                            "for any examination missed wholly or partly, and to protect the Petitioners' progression to the 2026–27 "
                            "academic year;"),
            explanation="The Supreme Court directed supplementary examinations for students who missed examinations wholly or partly.",
            authorities=[title]))
    if stay:
        updates.append(DocumentUpdate(
            title="Correct the reading of the 26 May 2026 stay",
            original_text=stay,
            suggested_text=(f"That the order of the Hon'ble Supreme Court dated 26 May 2026 staying the said directions operates "
                            f"prospectively, as clarified by the Hon'ble Supreme Court on {when} in {title}."),
            explanation="The Supreme Court clarified that its 26 May 2026 stay operates prospectively.",
            authorities=[title]))

    arguments = [
        HearingArgument(
            point_title="The Supreme Court order binds this Court (Article 141)",
            argument_script=(f"The order of the Hon'ble Supreme Court dated {when} in {title} is binding on this Hon'ble Court under "
                             "Article 141. It directs, as a one-time measure, that students whose 2025–26 session was ongoing on "
                             "3 November 2025 shall not be detained from final examinations solely for attendance shortage. "
                             "The Petitioners fall squarely within that class."),
            anticipated_objection=("The earlier High Court judgment does not bind this Court, and the 26 May 2026 stay revived "
                                   "the power to detain."),
            rebuttal=("The Petitioners do not rest on the earlier High Court judgment. The relief flows from the Supreme Court's own "
                      "order, which also clarified that the 26 May 2026 stay operates prospectively."),
            authority_cited=sc_cite),
        HearingArgument(
            point_title="'Final examinations' are not limited to final-year students",
            argument_script=("The order protects students from being prevented from appearing in final examinations for the 2025–26 "
                             "session. That means the semester-end examination concluding the 2025–26 session for every semester, "
                             "not only the last year of the course."),
            anticipated_objection="The relief is confined to students in the final year of the course.",
            rebuttal=("The order defines its class by the session (2025–26) and by whether the session was ongoing on "
                      "3 November 2025. It draws no line by year of study."),
            authority_cited=sc_cite),
        HearingArgument(
            point_title="No proof of individual reliance is required",
            argument_script=("Eligibility under the order turns on one fact: whether the student's 2025–26 session was ongoing on "
                             "3 November 2025. It does not ask whether a student individually relied on any earlier ruling."),
            anticipated_objection="Each Petitioner must show that they actually relied on the earlier ruling when missing classes.",
            rebuttal="The order grants one-time relief to a defined class of students; individual reliance is not a condition.",
            authority_cited=sc_cite),
        HearingArgument(
            point_title="Supplementary examinations for papers already missed",
            argument_script=("Where the Petitioners have missed examinations wholly or partly, the order directs that they be "
                             "permitted to take supplementary examinations for that session. The Petitioners seek exactly that."),
            anticipated_objection="The examinations are over and cannot be reopened for the Petitioners.",
            rebuttal=("The Supreme Court has already directed supplementary examinations for students who missed examinations "
                      "wholly or partly; the Petitioners seek only compliance with that direction."),
            authority_cited=sc_cite),
    ]
    earlier = [f"{a.case_title} ({a.court}, {a.date.isoformat()}{', ' + a.citation if a.citation else ''}): {a.note}"
               for a in match.relied_on_authorities]
    hierarchy = " ".join([*earlier, f"{title} (Supreme Court of India, {decided.isoformat()}): {match.binding_note}"])
    return PrecedentBriefDraft(
        why_it_impacts_case=(f"The Supreme Court decided {title} on {when}, after this petition was drafted, and it directly decides "
                             "whether students of the 2025–26 session may be detained for attendance shortage. The petition should "
                             "now rest on that binding order instead of the earlier persuasive ruling, and pray for the relief it grants."),
        binding_hierarchy_note=hierarchy, document_updates=updates, next_hearing_arguments=arguments)


# ---------------- Gemini brief ----------------

def _parse_json_object(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("No JSON object in the precedent brief response")
    return json.loads(text[start:end + 1])


def gemini_brief(match: PrecedentMatch, text: str, trace: list[str], step: TraceStep) -> PrecedentBriefDraft:
    from google.genai import types

    from .gemini_client import generate

    related = [match.judgment_id] + ([match.subsequent_hc_confirmation.id] if match.subsequent_hc_confirmation else [])
    prompt = ("MATCH (from the rules engine, do not change):\n" + match.model_dump_json(indent=2)
              + f"\n\nJudgment ids to look up: {related}\n\nPETITION TEXT:\n" + text[:12000])
    config = types.GenerateContentConfig(
        system_instruction=PRECEDENT_SYSTEM, tools=[lookup_judgment], temperature=0.2, thinking_config=drafting_thinking(),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=8))
    resp = generate(settings.model_reason, prompt, config, trace, step)
    return PrecedentBriefDraft.model_validate(_parse_json_object(resp.text or ""))


# ---------------- orchestration ----------------

def _cache_key(case: ExtractedCase, text: str, judgment_id: str | None) -> str:
    from .cache import CACHE_VERSION

    models = "|".join((settings.model_extract, settings.model_reason, settings.model_fallback))
    raw = f"{CACHE_VERSION}|{models}|{judgment_id}|{case.model_dump_json()}|{text}"
    return hashlib.sha256(raw.encode()).hexdigest()


def build_impact(case: ExtractedCase, text: str, judgment_id: str | None = None, assessments=None,
                 use_cache: bool = True) -> PrecedentImpact:
    """Match → brief (Gemini or deterministic) → verifier, with an audit trace. Raises NoPrecedentMatch."""
    key = _cache_key(case, text, judgment_id)
    if use_cache and key in _IMPACT_CACHE:
        return _IMPACT_CACHE[key].model_copy(update={"cached": True})
    start = perf_counter()
    steps: list[TraceStep] = []
    with timed_step(steps, "Precedent matcher", source="judgments.json") as s:
        matches = [m for m in match_precedents(case, text) if judgment_id in (None, m.judgment_id)]
        s.detail = f"{len(matches)} binding order(s) the document does not reflect yet"
    if not matches:
        raise NoPrecedentMatch(judgment_id or "no binding higher-court order matches this document")
    match = matches[0]

    trace: list[str] = []
    with timed_step(steps, "Precedent brief (function calling)", detail="Grounded on lookup_judgment and the petition text") as s:
        try:
            draft = gemini_brief(match, text, trace, s)
        except Exception as err:  # noqa: BLE001 - the brief must always be produced
            log.warning("Gemini precedent brief failed (%s); using the deterministic brief", err)
            s.model, s.status, s.tool_calls = None, "fallback", []
            s.detail = f"{fallback_reason(err)}; deterministic brief from the judgment records"
            draft = template_brief(match, text)

    with timed_step(steps, "Precedent verifier", source="judgments.json") as s:
        draft = verify_brief(draft)
        cards = draft.document_updates + draft.next_hearing_arguments
        ok = sum(c.verified for c in cards)
        s.detail = f"{ok}/{len(cards)} card(s) verified against the judgment records"
        if ok < len(cards):
            s.status = "flagged"

    confirmation = find_judgment(match.subsequent_hc_confirmation.id) if match.subsequent_hc_confirmation else None
    impact = PrecedentImpact(
        match=match, why_it_impacts_case=draft.why_it_impacts_case, binding_hierarchy_note=draft.binding_hierarchy_note,
        document_updates=draft.document_updates, next_hearing_arguments=draft.next_hearing_arguments,
        subsequent_hc_outcome=judgment_ref(confirmation) if confirmation else None, assessments=assessments or [],
        audit_trace=steps, total_latency_ms=int((perf_counter() - start) * 1000))
    if use_cache and any(st.model for st in steps):  # cache only what Gemini wrote
        _IMPACT_CACHE[key] = impact
    return impact
