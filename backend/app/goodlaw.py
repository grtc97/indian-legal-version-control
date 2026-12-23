"""Is this precedent still good law? Checks the judgments a document cites against data/treatments.json.

Deterministic: Gemini is not used. LexDiff only knows the judgments in that file, so finding nothing is never reported as
"good law": the citations it could not check are listed instead.
"""
from __future__ import annotations

import logging
import re
from datetime import date

from .data_store import get_treatments
from .models import AuthorityCheck, AuthorityReport
from .precedent_engine import binding_note, binding_status

log = logging.getLogger(__name__)

_REPORTED = re.compile(
    r"\((?:19|20)\d{2}\)\s*(?:Supp\.?\s*)?(?:\(\d+\)\s*)?\d*\s*(?:SCC|SCR|Cri\.?\s*L\.?\s*J\.?)\s*(?:\([A-Za-z&]+\)\s*)?\d+"
    r"|\b(?:19|20)\d{2}\s*(?:Supp\.?\s*)?\(\d+\)\s*(?:SCC|SCR)\s*\d+"
    r"|\bAIR\s*(?:19|20)\d{2}\s*[A-Z][A-Za-z]*\s*\d+"
    r"|\b(?:19|20)\d{2}\s+INSC\s+\d+"
    r"|\b(?:19|20)\d{2}\s+SCC\s*OnLine\s+[A-Za-z&]+\s+\d+")
MAX_UNCHECKED = 40


def _norm(text: str) -> str:
    """One spelling for names and citations: 'M.P. Sharma vs. State of U.P.' and '1996 (1) SCC 667' match their usual forms."""
    s = text.lower().replace("uttar pradesh", "u.p.").replace("&", " and ").replace(".", "")
    s = re.sub(r"\b(?:versus|vs)\b", "v", s)
    s = re.sub(r"\band (?:ors|others|anr|another)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return f" {' '.join(s.split())} "


def _found(t: dict, text: str) -> str | None:
    """'citation', 'name' or None. A name alone can belong to another case, so the lawyer is told to compare the citation."""
    if any(_norm(c) in text for c in t["citations"]):
        return "citation"
    return "name" if any(_norm(n) in text for n in t["names"]) else None


def _check(t: dict, text: str, state: str | None, drafted: date | None) -> AuthorityCheck | None:
    how = _found(t, text)
    if how is None:
        return None
    by = t["by"]
    decided = date.fromisoformat(by["date"])
    return AuthorityCheck(
        id=t["id"], case_title=t["case_title"], citation=t["citation"], court=t["court"], effect=t["effect"], point=t["point"],
        by_title=by["case_title"], by_citation=by["citation"], by_court=by["court"], by_date=decided, source_url=by["source_url"],
        source_is_quote=bool(by.get("source_is_quote")),
        weight=binding_note(binding_status(by["court_level"], by["state"], state), by["court"], state),
        name_only=how == "name" and bool(t["citations"]),
        decided_after_document=bool(drafted and drafted < decided),
        later_case_cited=any(_norm(n) in text for n in by["names"]) or bool(by["citation"] and _norm(by["citation"]) in text),
        verified=bool(t.get("verified")))


def check_text(text: str, state: str | None = None, drafted: date | None = None) -> AuthorityReport:
    """Every cited judgment a later court has overruled, stayed or changed, and the reported citations LexDiff has no record of."""
    plain = _norm(text)
    treatments = get_treatments()
    warnings = [c for t in treatments if (c := _check(t, plain, state, drafted))]
    known = {_norm(c) for t in treatments for c in [*t["citations"], t["by"]["citation"] or ""]}
    unchecked = dict.fromkeys(" ".join(m.group().split()) for m in _REPORTED.finditer(text))
    unchecked = [c for c in unchecked if _norm(c) not in known]
    return AuthorityReport(warnings=warnings, unchecked=unchecked[:MAX_UNCHECKED], records=len(treatments))


def search(query: str, state: str | None = None) -> AuthorityReport:
    """A name or citation typed by the user. Part of a name is enough: 'Salauddin' finds the full title."""
    report = check_text(query, state)
    wanted, seen = _norm(query), {w.id for w in report.warnings}
    if len(wanted.strip()) >= 4:
        for t in get_treatments():
            if t["id"] not in seen and (wanted in _norm(t["case_title"]) or any(wanted in _norm(n) for n in t["names"])):
                report.warnings.append(_check(t, _norm(t["case_title"] + " " + " ".join(t["citations"] + t["names"])), state, None))
    for w in report.warnings:
        w.later_case_cited = False  # only meaningful inside a document
    return report

