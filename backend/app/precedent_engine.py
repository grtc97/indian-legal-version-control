"""Deterministic precedent matcher: which binding higher-court orders does this document not yet reflect?

A judgment record fires for a document when:
  (a) the document deals with the judgment's subject (its `triggers` words appear in the document or its
      citations, e.g. "attendance" + "Rule 12"),
  (b) the document predates the decision, or does not cite it yet, and
  (c) the deciding court has authority over the case's forum: the Supreme Court binds every court
      (Article 141); a High Court binds only within its own state and is persuasive elsewhere.
Gemini is never involved here; it only drafts on top of these matches (precedent_brief.py).
"""
from __future__ import annotations

import logging
from datetime import date

from .data_store import HIGH_COURTS, precedent_records, state_code
from .models import AuthorityStatus, ExtractedCase, JudgmentRef, PrecedentMatch

log = logging.getLogger(__name__)

BINDING_ART_141 = "BINDING_ART_141"
BINDING_HC = "BINDING_HC"
PERSUASIVE_ONLY = "PERSUASIVE_ONLY"


def binding_status(court_level: str | None, court_state: str | None, case_state: str | None) -> str:
    """Supreme Court: binding everywhere (Art. 141). High Court: binding in every state it serves, persuasive elsewhere."""
    if court_level == "SC":
        return BINDING_ART_141
    if court_state and case_state and court_state.strip().lower() == case_state.strip().lower():
        return BINDING_HC
    court = HIGH_COURTS.get(state_code(court_state) or "")
    return BINDING_HC if court and court == HIGH_COURTS.get(state_code(case_state) or "") else PERSUASIVE_ONLY


def binding_note(status: str, court: str, case_state: str | None) -> str:
    forum = f"courts in {case_state}" if case_state else "this court"
    return {
        BINDING_ART_141: f"{court}: binding on all courts in India under Article 141 of the Constitution.",
        BINDING_HC: f"{court}: binding on {forum}.",
        PERSUASIVE_ONLY: f"{court}: persuasive only before {forum}; not binding.",
    }[status]


def _mentions(text: str, names: list[str]) -> bool:
    low = text.lower()
    return any(n and n.lower() in low for n in names)


def _triggered(judgment: dict, haystack: str) -> list[str]:
    """Trigger words found; empty list if the document is not about this judgment's subject."""
    triggers = judgment.get("triggers") or {}
    low = haystack.lower()
    all_of = [w for w in triggers.get("all_of", []) if w.lower() in low]
    any_of = [w for w in triggers.get("any_of", []) if w.lower() in low]
    if len(all_of) < len(triggers.get("all_of", [])) or (triggers.get("any_of") and not any_of):
        return []
    return all_of + any_of


def _relied_on(judgment: dict, text: str, case_state: str | None) -> list[AuthorityStatus]:
    """Earlier decisions in the judgment's chain that the document itself relies on, with their weight here."""
    out = []
    for event in judgment.get("background_timeline", []):
        if event["case_title"] == judgment["case_title"] or not _mentions(text, event.get("aliases", [])):
            continue
        status = binding_status(event.get("court_level"), event.get("state"), case_state)
        note = binding_note(status, event["court"], case_state)
        out.append(AuthorityStatus(case_title=event["case_title"], court=event["court"], date=date.fromisoformat(event["date"]),
                                   citation=event.get("citation"), binding_status=status, note=f"{note} {event['event']}"))
    return out


def _confirmation(judgment_id: str, case_state: str | None) -> JudgmentRef | None:
    """A same-state High Court decision that later applied this judgment (shown as real-world confirmation)."""
    for j in precedent_records():
        if j.get("applied_precedent_id") == judgment_id and binding_status(j.get("court_level"), j.get("state"), case_state) == BINDING_HC:
            return judgment_ref(j)
    return None


def judgment_ref(j: dict) -> JudgmentRef:
    return JudgmentRef(id=j["id"], case_title=j["case_title"], court=j["court"], decision_date=date.fromisoformat(j["decision_date"]),
                       case_number=j.get("case_number"), citation=j.get("citation"), bench=j.get("bench"),
                       binding_scope=j.get("binding_scope"), holding_summary=j.get("holding_summary"), source_url=j.get("source_url"))


def match_precedents(case: ExtractedCase, document_text: str = "") -> list[PrecedentMatch]:
    """Binding higher-court orders that affect this document and that it does not reflect yet."""
    citations = " ".join(f"{c.act} {c.section} {c.context}" for c in case.citations)
    haystack = f"{document_text}\n{citations}"
    matches: list[PrecedentMatch] = []
    for j in precedent_records():
        found = _triggered(j, haystack)
        if not found:
            continue
        decided = date.fromisoformat(j["decision_date"])
        cites_it = _mentions(haystack, [j["case_title"], *j.get("aliases", [])])
        predates = case.filing_date is not None and case.filing_date < decided
        if cites_it and not predates:
            continue  # the document already reflects this decision
        status = binding_status(j.get("court_level"), j.get("state"), case.state)
        if status == PERSUASIVE_ONLY:
            continue  # alerts are for binding orders; persuasive ones appear as context only
        reasons = [f"Deals with the judgment's subject (found: {', '.join(found)})."]
        if predates:
            reasons.append(f"Drafted on {case.filing_date.isoformat()}, before the decision on {decided.isoformat()}.")
        elif case.filing_date is None:
            reasons.append("Filing date not found; the document does not cite this decision.")
        else:
            reasons.append("The document does not cite this decision.")
        matches.append(PrecedentMatch(
            judgment_id=j["id"], case_title=j["case_title"], case_number=j.get("case_number"), court=j["court"],
            decision_date=decided, binding_status=status, binding_note=binding_note(status, j["court"], case.state),
            reasons=reasons, source_url=j.get("source_url"),
            relied_on_authorities=_relied_on(j, haystack, case.state),
            subsequent_hc_confirmation=_confirmation(j["id"], case.state),
        ))
    log.info("Precedent matcher: %d match(es)", len(matches))
    return matches
