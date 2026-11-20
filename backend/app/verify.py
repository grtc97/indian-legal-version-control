"""Step 4: verify every redline against the law data before showing it.

Any statutory reference in the suggested text that LexDiff cannot find in its
verified data is flagged, and a redline whose target provision disagrees with
the rules engine is flagged. Redlines the engine did not ask for are dropped.

The reference parser understands the forms lawyers and Gemini actually write:
"Section 528 of the BNSS", "Sections 303(2) and 351(2) of the Bharatiya Nyaya
Sanhita, 2023", "BNS 318(4)", "u/s 438 Cr.P.C.", "Section 173, BNSS".
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .data_store import NEW_CRIMINAL_CODES, LawIndex, normalize_act, normalize_section
from .models import Assessment, Redline, Status

# Longest names first, so "BNSS" is never read as "BNS".
_ACTS = (r"Bharatiya Nagarik Suraksha Sanhita|Bharatiya Nyaya Sanhita|Bharatiya Sakshya Adhiniyam|"
         r"Indian Penal Code|Code of Criminal Procedure|Indian Evidence Act|"
         r"BNSS|BNS|BSA|IPC|Cr\.?\s?P\.?\s?C\.?|IEA")
_ACT = rf"(?P<act>(?:{_ACTS})(?!\w)(?:,?\s*(?:18|19|20)\d\d)?)"
_SEC = r"\d+[A-Z]?(?:\(\d+\)|\([a-z]{1,3}\))*"
_ITEM = rf"(?:Sections?\s+)?{_SEC}"  # "Section 438 or Section 439 of the ..." is one list
_LIST = rf"(?P<list>{_SEC}(?:\s*(?:,\s*and|,|/|&|\band\b|\bor\b)\s*{_ITEM})*)"
_PATTERNS = [
    # Section(s) 303(2) and 351(2) of the BNS · u/s 438 CrPC · ss. 303(2), 351(2) BNS
    ("list_then_act", re.compile(
        rf"(?:\bSections?|\bSecs?\.?|\bss?\.|\bu/s\.?)\s*{_LIST}\s*,?\s*(?:of\s+(?:the\s+)?)?{_ACT}", re.IGNORECASE)),
    # BNSS, Section 173 · Bharatiya Nyaya Sanhita, 2023, s. 303(2)
    ("act_then_list", re.compile(rf"{_ACT}\s*,?\s*(?:Sections?|Secs?\.?|ss?\.)\s*{_LIST}", re.IGNORECASE)),
    # BNS 318(4) · IPC 377 (short codes only, so years after full names are never read as sections)
    ("short", re.compile(rf"\b(?P<act>BNSS|BNS|BSA|IPC|CrPC|IEA)\s+{_LIST}(?![\w(])")),
]
_SEC_ONLY = re.compile(_SEC)
_YEAR = re.compile(r",?\s*(?:18|19|20)\d\d$")


@dataclass(frozen=True)
class RefSpan:
    """One statutory reference found in a text, with its position (for in-place rewriting)."""
    start: int
    end: int
    kind: str           # list_then_act | act_then_list | short
    act: str            # canonical act code, e.g. "CrPC"
    act_text: str       # the act as written, e.g. "Code of Criminal Procedure, 1973"
    sections: tuple[str, ...]      # normalised, e.g. ("438", "439")
    raw_sections: tuple[str, ...]  # as written


def reference_spans(text: str) -> list[RefSpan]:
    """Non-overlapping statutory references in `text`, in order (earliest, then longest, wins)."""
    found: list[RefSpan] = []
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            raw = tuple(_SEC_ONLY.findall(m.group("list")))
            act_text = m.group("act")
            found.append(RefSpan(m.start(), m.end(), kind, normalize_act(_YEAR.sub("", act_text)), act_text,
                                 tuple(normalize_section(x) for x in raw), raw))
    spans: list[RefSpan] = []
    for ref in sorted(found, key=lambda r: (r.start, -(r.end - r.start))):
        if all(ref.start >= kept.end or ref.end <= kept.start for kept in spans):
            spans.append(ref)
    return sorted(spans, key=lambda r: r.start)


def referenced_provisions(text: str) -> list[tuple[str, str]]:
    """Every (act code, section) referenced in `text`, de-duplicated, in order of appearance."""
    out: list[tuple[str, str]] = []
    for ref in reference_spans(text):
        for sec in ref.sections:
            if (ref.act, sec) not in out:
                out.append((ref.act, sec))
    return out


def _engine_mismatches(refs: list[tuple[str, str]], assessments: list[Assessment]) -> list[str]:
    """Problems where the suggested text contradicts the rules engine."""
    problems: list[str] = []
    single = len(assessments) == 1
    for a in assessments:
        if a.status == Status.REPEALED:
            # A single redline for a repealed provision must not invent a new-code "equivalent".
            invented = [f"{act} {s}" for act, s in refs if act in NEW_CRIMINAL_CODES]
            if single and invented:
                problems.append(f"{a.act} {a.section} has no equivalent per the rules engine, "
                                f"but the text cites {', '.join(invented)}")
            continue
        if not a.new_section:
            continue
        target_act = normalize_act(a.new_act or "")
        cited = [s for act, s in refs if act == target_act]
        if cited and normalize_section(a.new_section) not in cited:
            problems.append(f"Expected {a.new_act} {a.new_section} for {a.act} {a.section} per the rules engine")
        elif not cited and target_act in NEW_CRIMINAL_CODES:
            # The text must actually cite the engine's target; citing some other known section is not enough.
            problems.append(f"Does not cite {a.new_act} {a.new_section}, the rules engine's target for {a.act} {a.section}")
    return problems


def verify_redline(r: Redline, assessments: list[Assessment] | Assessment | None, index: LawIndex) -> Redline:
    """Mark a redline verified only if every reference is known and agrees with the engine."""
    if isinstance(assessments, Assessment):
        assessments = [assessments]
    refs = referenced_provisions(r.suggested_text)
    known = index.known_provisions()
    problems: list[str] = []
    if unknown := [f"{a} {s}" for a, s in refs if (a, s) not in known]:
        problems.append("Not in verified data: " + ", ".join(unknown))
    problems += _engine_mismatches(refs, assessments or [])
    return r.model_copy(update={
        "verified": not problems,
        "verification_note": "; ".join(problems) if problems else "Verified against bare-Act data",
    })


ACTIONABLE = (Status.RENUMBERED, Status.CHANGED, Status.REPEALED)


def verify_all(redlines: list[Redline], assessments: list[Assessment], index: LawIndex,
               statuses: tuple[Status, ...] = ACTIONABLE) -> list[Redline]:
    """Verify each redline against the assessments it covers; drop redlines for citations whose status
    is not in `statuses` (by default: anything the engine did not ask to change)."""
    by_key = {(normalize_act(a.act), normalize_section(a.section)): a for a in assessments}
    out = []
    for r in redlines:
        sections = [s for s in re.split(r",\s*|\s+and\s+", r.section) if s.strip()]
        matched = [by_key.get((normalize_act(r.act), normalize_section(s))) for s in sections]
        matched = [a for a in matched if a is not None and a.status in statuses]
        if not matched:
            continue  # drafted something the engine did not ask for: drop it
        out.append(verify_redline(r, matched, index))
    return out
