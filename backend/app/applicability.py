"""Applicability Engine: decides which version of a law applies to a citation.

Deterministic on purpose. Legal correctness must not depend on a language model;
Gemini only explains and drafts on top of these decisions.

Rules (criminal law transition, 1 July 2024):
- Substantive (IPC -> BNS): the date of the offence decides. Offences before
  1 July 2024 stay under the IPC even if the FIR or document is later.
- Procedural (CrPC -> BNSS) and evidence (IEA -> BSA), BNSS s.531(2)(a):
  * proceeding filed before 1 July 2024 -> old code continues;
  * FIR/investigation pending before 1 July 2024 and a fresh application filed
    after -> High Courts differ -> Needs review;
  * nothing pending before 1 July 2024 -> new code applies.
- Regulations / other instruments: the superseding instrument applies from its
  effective date.
"""
from __future__ import annotations

from datetime import date

from .data_store import NEW_CRIMINAL_CODES, LawIndex, LawRow, normalize_act, normalize_section
from .models import Assessment, ExtractedCase, Status

TRANSITION_DATE = date(2024, 7, 1)

# Which High Court binds courts in a state (extend as needed).
_BINDING_HC = {
    "maharashtra": "Bombay High Court", "goa": "Bombay High Court",
    "delhi": "Delhi High Court", "rajasthan": "Rajasthan High Court",
    "punjab": "Punjab & Haryana High Court", "haryana": "Punjab & Haryana High Court",
    "assam": "Gauhati High Court", "uttar pradesh": "Allahabad High Court",
    "bihar": "Patna High Court", "karnataka": "Karnataka High Court",
}

_S531_SPLIT = (
    "High Courts differ on BNSS s.531(2)(a) when the FIR was pending before 1 July 2024 "
    "and a fresh application is filed after it: Delhi, Punjab & Haryana and Gauhati HCs "
    "apply the BNSS; Rajasthan HC and a Bombay HC bench have held the CrPC continues "
    "for investigations pending before that date."
)

_CATEGORY_TO_STATUS = {
    "Valid": Status.VALID,
    "Renumbered": Status.RENUMBERED,
    "Changed": Status.CHANGED,
    "Repealed": Status.REPEALED,
}


def binding_court(state: str | None) -> str | None:
    return _BINDING_HC.get((state or "").strip().lower())


def _sources(row: LawRow) -> list[str]:
    return [s for s in (row.source_citation, row.source_url) if s]


def _mapped(row: LawRow, act: str, section: str, reason: str, confidence: float) -> Assessment:
    """Assessment for a citation that should move to its mapped provision."""
    return Assessment(
        act=act, section=section,
        status=_CATEGORY_TO_STATUS.get(row.change_category, Status.NEEDS_REVIEW),
        reason=reason,
        confidence=confidence,
        new_act=row.new_act or None,
        new_section=row.new_section or None,
        key_delta=row.key_delta,
        sources=_sources(row),
    )


def _review(act: str, section: str, reason: str, row: LawRow | None = None,
            binding_note: str | None = None) -> Assessment:
    return Assessment(
        act=act, section=section, status=Status.NEEDS_REVIEW, reason=reason, confidence=0.5,
        new_act=(row.new_act or None) if row else None,
        new_section=(row.new_section or None) if row else None,
        key_delta=row.key_delta if row else None,
        sources=_sources(row) if row else [],
        binding_note=binding_note,
    )


def assess_citation(act: str, section: str, case: ExtractedCase, index: LawIndex) -> Assessment:
    """Assess one citation against the facts of the case."""
    act_code, sec = normalize_act(act), normalize_section(section)

    # A new-code citation (BNS/BNSS/BSA) for facts that predate the transition.
    if act_code in NEW_CRIMINAL_CODES:
        row = index.by_new(act_code, sec)
        relevant = case.offence_date if act_code == "BNS" else (case.fir_date or case.filing_date)
        if relevant is None:
            needed = "offence date" if act_code == "BNS" else "FIR or filing date"
            return _review(act_code, sec, f"{act_code} is cited but the {needed} was not found; it decides "
                                          f"whether the new code applies to these facts.", row)
        if relevant < TRANSITION_DATE:
            old = f"the corresponding old provision is {row.old_act} {row.old_section}" if row else \
                "the old code may still apply"
            return _review(act_code, sec,
                           f"{act_code} is cited, but the relevant date ({relevant.isoformat()}) is before "
                           f"1 July 2024; {old}.", row)
        reason = f"{act_code} is in force for these facts." + (
            "" if row else " This section is not in LexDiff's verified data; check the text manually.")
        return Assessment(act=act_code, section=sec, status=Status.VALID, confidence=0.9 if row else 0.6,
                          reason=reason, sources=_sources(row) if row else [])

    row = index.by_old(act_code, sec)
    if row is None:
        return _review(act_code, sec, "This provision is not in LexDiff's verified database yet; check it manually.")

    if row.change_category == "Valid":
        return _mapped(row, act_code, sec, "No change to this provision.", 0.95)

    if row.law_type == "substantive":
        return _assess_substantive(row, act_code, sec, case)
    if row.law_type in ("procedural", "evidence"):
        return _assess_procedural(row, act_code, sec, case)
    return _assess_regulation(row, act_code, sec, case)


def _assess_substantive(row: LawRow, act: str, sec: str, case: ExtractedCase) -> Assessment:
    if case.offence_date is None:
        return _review(act, sec, "Offence date not found; it decides whether the IPC or the BNS applies.", row)
    if case.offence_date < TRANSITION_DATE:
        return Assessment(
            act=act, section=sec, status=Status.OLD_LAW_APPLIES, confidence=0.95,
            reason=(f"Offence on {case.offence_date.isoformat()} is before 1 July 2024, so the {act} "
                    f"continues to govern the offence (no retrospective penal law, Art. 20(1)). "
                    f"Do not replace with {row.new_act or 'the new code'} {row.new_section}."),
            new_act=row.new_act or None, new_section=row.new_section or None,
            key_delta=row.key_delta, sources=_sources(row),
        )
    if row.change_category == "Repealed":
        return _mapped(row, act, sec,
                       f"Offence on {case.offence_date.isoformat()} is after 1 July 2024 and {act} {sec} "
                       f"has no corresponding provision in the {('BNS' if act == 'IPC' else 'new code')}.", 0.9)
    return _mapped(row, act, sec,
                   f"Offence on {case.offence_date.isoformat()} is on or after 1 July 2024, so "
                   f"{row.new_act} {row.new_section} applies.", 0.9)


def _assess_procedural(row: LawRow, act: str, sec: str, case: ExtractedCase) -> Assessment:
    filing = case.filing_date
    if filing is None:
        return _review(act, sec, "Filing date not found; it decides whether the old or new procedure applies.", row)
    if filing < TRANSITION_DATE:
        return Assessment(
            act=act, section=sec, status=Status.OLD_LAW_APPLIES, confidence=0.9,
            reason=f"Filed on {filing.isoformat()}, before 1 July 2024; the {act} continues to govern it (BNSS s.531(2)(a)).",
            new_act=row.new_act or None, new_section=row.new_section or None,
            key_delta=row.key_delta, sources=_sources(row),
        )
    pending_before = case.fir_date is not None and case.fir_date < TRANSITION_DATE
    if pending_before:
        court = binding_court(case.state)
        note = (f"Binding in {case.state}: {court}. Other High Courts' views are persuasive only."
                if court else "Check which High Court binds this court.")
        return _review(act, sec,
                       f"FIR registered {case.fir_date.isoformat()} (before 1 July 2024) and application "
                       f"filed {filing.isoformat()} (after it). {_S531_SPLIT}",
                       row, binding_note=note)
    if case.fir_date is None and (case.offence_date is None or case.offence_date < TRANSITION_DATE):
        known = (f"the offence ({case.offence_date.isoformat()}) predates 1 July 2024"
                 if case.offence_date else "the offence date is also missing")
        return _review(act, sec, f"FIR date not found and {known}; whether a proceeding was pending "
                                 "on 1 July 2024 decides CrPC vs BNSS.", row)
    return _mapped(row, act, sec,
                   f"Nothing was pending before 1 July 2024 (FIR {case.fir_date.isoformat() if case.fir_date else 'n/a'}, "
                   f"filed {filing.isoformat()}), so {row.new_act} {row.new_section} applies.", 0.9)


def _assess_regulation(row: LawRow, act: str, sec: str, case: ExtractedCase) -> Assessment:
    event = case.filing_date or case.offence_date
    if event is None:
        return _review(act, sec, "No date found to compare with the superseding instrument.", row)
    if event < row.effective_from:
        return Assessment(act=act, section=sec, status=Status.VALID, confidence=0.85,
                          reason=f"The replacement took effect on {row.effective_from.isoformat()}, after this document's date.",
                          sources=_sources(row))
    return _mapped(row, act, sec,
                   f"{row.new_act} took effect on {row.effective_from.isoformat()}, before this document "
                   f"({event.isoformat()}); cite {row.new_act} {row.new_section}.", 0.85)


def assess_case(case: ExtractedCase, index: LawIndex) -> list[Assessment]:
    """Assess every unique citation in the case, in document order."""
    seen: set[tuple[str, str]] = set()
    out: list[Assessment] = []
    for c in case.citations:
        key = (normalize_act(c.act), normalize_section(c.section))
        if key in seen:
            continue
        seen.add(key)
        out.append(assess_citation(c.act, c.section, case, index))
    return out
