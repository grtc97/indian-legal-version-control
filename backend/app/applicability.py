"""Applicability Engine: decides which version of a law applies to a citation.

Deterministic on purpose. Legal correctness must not depend on a language model;
Gemini only explains and drafts on top of these decisions.

Rules (criminal law transition, 1 July 2024):
- Substantive (IPC -> BNS): the date of the offence decides. Offences before
  1 July 2024 stay under the IPC even if the FIR or document is later. An offence
  (or several incidents) running across that date -> Needs review.
- Procedural (CrPC -> BNSS) and evidence (IEA -> BSA), BNSS s.531(2)(a):
  * proceeding filed before 1 July 2024 -> old code continues;
  * FIR/investigation pending before 1 July 2024 and a fresh application filed
    after -> High Courts differ -> Needs review;
  * nothing pending before 1 July 2024 -> new code applies.
- Regulations / other instruments: the superseding instrument applies from its
  effective date.

On top of the text in force, assess_citation() then applies, in this order:
1. amendments and ordinances to the same section, by the deciding date;
2. the case's own state's changes to the section;
3. what a court did to it. A ruling reaches back to the beginning, whatever its own
   date, unless the court limited it (CBI v. R.R. Kishore, Constitution Bench, 2023);
4. a note when the newer law may be lighter for the accused (T. Barai v. Henry Ah Hoe).
A state or court event that no lawyer has verified always gives Needs review.
"""
from __future__ import annotations

from datetime import date

from .data_store import (
    AMENDED,
    COURT_EVENTS,
    FROM_JUDGMENT,
    HIGH_COURTS,
    NEW_CRIMINAL_CODES,
    NOT_IN_FORCE,
    OLD_CRIMINAL_CODES,
    ORDINANCE,
    PENAL_ACTS,
    READ_DOWN,
    REPEALED,
    STATE_NAMES,
    STAYED,
    STRUCK_DOWN,
    LawEvent,
    LawIndex,
    find_judgment,
    normalize_act,
    normalize_section,
    state_code,
)
from .models import Assessment, ExtractedCase, Status
from .precedent_engine import PERSUASIVE_ONLY, binding_status

TRANSITION_DATE = date(2024, 7, 1)

# Which High Court binds courts in a state (extend as needed).
_S531_SPLIT = (
    "High Courts differ on BNSS s.531(2)(a) when the FIR was pending before 1 July 2024 "
    "and a fresh application is filed after it: Delhi, Punjab & Haryana and Gauhati HCs "
    "apply the BNSS; Rajasthan HC has held the CrPC continues for investigations pending "
    "before that date. A single judge of the Bombay HC at Goa (Chowgule, 2 August 2024) held "
    "that the investigation stays under the CrPC, but an anticipatory bail application filed "
    "after 1 July 2024 comes under BNSS 482."
)

_CATEGORY_TO_STATUS = {"Renumbered": Status.RENUMBERED, "Changed": Status.CHANGED}
_TEXT_REPLACED = (Status.RENUMBERED, Status.CHANGED, Status.REPEALED)  # the cited text no longer governs these facts


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def binding_court(state: str | None) -> str | None:
    return HIGH_COURTS.get(state_code(state) or "")


def _straddles(case: ExtractedCase, cut: date = TRANSITION_DATE) -> bool:
    """True if the offence, or a series of incidents, falls on both sides of `cut`."""
    if case.offence_date is None or case.offence_end_date is None:
        return False
    first, last = sorted((case.offence_date, case.offence_end_date))
    return first < cut <= last


def _straddle_reason(case: ExtractedCase) -> str:
    first, last = sorted((case.offence_date, case.offence_end_date))
    return (f"The offence dates run from {first.isoformat()} to {last.isoformat()}, across 1 July 2024. Acts before that "
            "date fall under the IPC (Art. 20(1)); acts on or after it can fall under the BNS. Whether one code or both "
            "apply depends on whether this is one continuing offence or separate incidents: check it for each charge.")


def _mapped(row: LawEvent, act: str, section: str, reason: str, confidence: float) -> Assessment:
    """Assessment for a citation that should move to its mapped provision."""
    return Assessment(
        act=act, section=section,
        status=Status.REPEALED if row.event_type == REPEALED else _CATEGORY_TO_STATUS.get(row.change_category, Status.NEEDS_REVIEW),
        reason=reason,
        confidence=confidence,
        new_act=row.successor_act or None,
        new_section=row.successor_section or None,
        key_delta=row.key_delta,
        sources=row.sources,
    )


def _review(act: str, section: str, reason: str, row: LawEvent | None = None,
            binding_note: str | None = None) -> Assessment:
    return Assessment(
        act=act, section=section, status=Status.NEEDS_REVIEW, reason=reason, confidence=0.5,
        new_act=(row.successor_act or None) if row else None,
        new_section=(row.successor_section or None) if row else None,
        key_delta=row.key_delta if row else None,
        sources=row.sources if row else [],
        binding_note=binding_note,
    )


def assess_citation(act: str, section: str, case: ExtractedCase, index: LawIndex) -> Assessment:
    """Assess one citation against the facts of the case: the text in force first, then what changed it."""
    act_code, sec = normalize_act(act), normalize_section(section)
    a = _assess_text(act_code, sec, case, index)
    events = index.events_for(act_code, sec)
    a = _apply_amendments(a, [e for e in events if e.national and e.event_type in (AMENDED, ORDINANCE)], case)
    a = _apply_state_law(a, [e for e in index.timeline(act_code, sec) if not e.national], case)
    a = _apply_court_events(a, [e for e in events if e.is_court], case)
    return _note_lighter_law(a, index)


def _assess_text(act_code: str, sec: str, case: ExtractedCase, index: LawIndex) -> Assessment:
    """Which provision's text governs these facts, from all-India legislation alone."""

    # A new-code citation (BNS/BNSS/BSA) for facts that predate the transition.
    if act_code in NEW_CRIMINAL_CODES:
        row = index.predecessor(act_code, sec)
        if act_code == "BNS" and _straddles(case):
            return _review(act_code, sec, _straddle_reason(case), row)
        relevant = case.offence_date if act_code == "BNS" else (case.fir_date or case.filing_date)
        if relevant is None:
            needed = "offence date" if act_code == "BNS" else "FIR or filing date"
            return _review(act_code, sec, f"{act_code} is cited but the {needed} was not found; it decides "
                                          f"whether the new code applies to these facts.", row)
        if relevant < TRANSITION_DATE:
            old = f"the corresponding old provision is {row.act} {row.section}" if row else \
                "the old code may still apply"
            return _review(act_code, sec,
                           f"{act_code} is cited, but the relevant date ({relevant.isoformat()}) is before "
                           f"1 July 2024; {old}.", row)
        if dormant := next((e for e in index.events_for(act_code, sec)
                            if e.national and e.event_type == NOT_IN_FORCE and e.active_on(relevant)), None):
            return _not_in_force(dormant, act_code, sec)
        if row is None and (parts := index.subsections_of(act_code, sec)):  # "BNS 318" where 318(2) and 318(4) are recorded
            listed = ", ".join(sorted({e.successor_section for e in parts}))
            return Assessment(act=act_code, section=sec, status=Status.VALID, confidence=0.8, sources=parts[0].sources,
                              reason=f"{act_code} is in force for these facts. LexDiff has {listed}: cite the exact sub-section.")
        if row is None:  # the code applies, but this section may not exist or may not be in force (e.g. BNS 106(2))
            return _review(act_code, sec, f"{act_code} applies to these facts, but this section is not in LexDiff's verified "
                                          "data. Check that it exists and is in force before citing it.")
        return Assessment(act=act_code, section=sec, status=Status.VALID, confidence=0.9,
                          reason=f"{act_code} is in force for these facts.", sources=row.sources)

    row = index.transition(act_code, sec)
    if row is None:
        whole = sec.split("(")[0]
        if whole != sec and index.transition(act_code, whole):  # "IPC 376(2)(n)" where only section 376 is recorded
            a = _assess_text(act_code, whole, case, index).model_copy(update={"section": sec})
            if a.status in _TEXT_REPLACED:
                return _to_review(a, f"{a.reason} LexDiff has this change for {act_code} {whole} as a whole; check where "
                                     f"{sec} went before changing it.")
            return a
        start = index.enacted(act_code, sec)
        if start is None:
            return _review(act_code, sec, "This provision is not in LexDiff's verified database yet; check it manually.")
        return _assess_unreplaced(start, act_code, sec, case)

    if row.law_type == "substantive":
        return _assess_substantive(row, act_code, sec, case)
    if row.law_type in ("procedural", "evidence"):
        return _assess_procedural(row, act_code, sec, case)
    return _assess_regulation(row, act_code, sec, case)


def _not_in_force(e: LawEvent, act: str, sec: str) -> Assessment:
    reason = f"{act} {sec} has been enacted but is not in force ({e.instrument}). {e.key_delta}"
    if not e.verified:
        return _review(act, sec, f"{reason} This record is awaiting lawyer sign-off.", e)
    return Assessment(act=act, section=sec, status=Status.NOT_IN_FORCE, confidence=0.9, reason=reason,
                      key_delta=e.key_delta, sources=e.sources)


def _assess_unreplaced(start: LawEvent, act: str, sec: str, case: ExtractedCase) -> Assessment:
    """A section no later Act has replaced. A penal section must already have been in force when the offence happened."""
    if start.law_type == "substantive":
        if case.offence_date is None:
            return _review(act, sec, "Offence date not found; it decides whether this section was in force.", start)
        if case.offence_date < start.event_date:
            return _review(act, sec, f"This section took effect on {_day(start.event_date)}, after the offence began "
                                     f"({case.offence_date.isoformat()}). It cannot punish earlier acts (Art. 20(1)).", start)
    return Assessment(act=act, section=sec, status=Status.VALID, reason="No change to this provision.", confidence=0.95,
                      key_delta=start.key_delta, sources=start.sources)


def _assess_substantive(row: LawEvent, act: str, sec: str, case: ExtractedCase) -> Assessment:
    if case.offence_date is None:
        return _review(act, sec, "Offence date not found; it decides whether the IPC or the BNS applies.", row)
    cut = row.event_date
    if _straddles(case, cut):
        return _review(act, sec, _straddle_reason(case), row)
    if case.offence_date < cut:
        return Assessment(
            act=act, section=sec, status=Status.OLD_LAW_APPLIES, confidence=0.95,
            reason=(f"Offence on {case.offence_date.isoformat()} is before {_day(cut)}, so the {act} "
                    f"continues to govern the offence (no retrospective penal law, Art. 20(1)). "
                    + (f"Do not replace with {row.successor_act} {row.successor_section}." if row.successor_act
                       else "The new code has no matching section.")),
            new_act=row.successor_act or None, new_section=row.successor_section or None,
            key_delta=row.key_delta, sources=row.sources,
        )
    if row.event_type == REPEALED:
        return _mapped(row, act, sec,
                       f"Offence on {case.offence_date.isoformat()} is after {_day(cut)} and {act} {sec} "
                       f"has no corresponding provision in the {('BNS' if act == 'IPC' else 'new code')}.", 0.9)
    return _mapped(row, act, sec,
                   f"Offence on {case.offence_date.isoformat()} is on or after {_day(cut)}, so "
                   f"{row.successor_act} {row.successor_section} applies.", 0.9)


def _assess_procedural(row: LawEvent, act: str, sec: str, case: ExtractedCase) -> Assessment:
    if act not in OLD_CRIMINAL_CODES:
        # BNSS s.531 only covers the 2024 codes; other Acts need their own savings clause, which is not modelled.
        return _review(act, sec, "The transition rule for this procedural change is not in LexDiff's data; check its savings clause.", row)
    filing = case.filing_date
    if filing is None:
        return _review(act, sec, "Filing date not found; it decides whether the old or new procedure applies.", row)
    if filing < TRANSITION_DATE:
        return Assessment(
            act=act, section=sec, status=Status.OLD_LAW_APPLIES, confidence=0.9,
            reason=f"Filed on {filing.isoformat()}, before 1 July 2024; the {act} continues to govern it (BNSS s.531(2)(a)).",
            new_act=row.successor_act or None, new_section=row.successor_section or None,
            key_delta=row.key_delta, sources=row.sources,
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
                   f"filed {filing.isoformat()}), so {row.successor_act} {row.successor_section} applies.", 0.9)


def _assess_regulation(row: LawEvent, act: str, sec: str, case: ExtractedCase) -> Assessment:
    event = case.filing_date or case.offence_date
    if event is None:
        return _review(act, sec, "No date found to compare with the superseding instrument.", row)
    if event < row.event_date:
        return Assessment(act=act, section=sec, status=Status.VALID, confidence=0.85,
                          reason=f"The replacement took effect on {row.event_date.isoformat()}, after this document's date.",
                          sources=row.sources)
    return _mapped(row, act, sec,
                   f"{row.successor_act} took effect on {row.event_date.isoformat()}, before this document "
                   f"({event.isoformat()}); cite {row.successor_act} {row.successor_section}.", 0.85)


def _deciding_dates(law_type: str, case: ExtractedCase) -> tuple[date | None, date | None]:
    """First and last date that decide the law: the offence for penal sections, the filing for everything else."""
    if law_type == "substantive":
        dates = sorted(d for d in (case.offence_date, case.offence_end_date) if d)
        return (dates[0], dates[-1]) if case.offence_date else (None, None)
    return case.filing_date, case.filing_date


def _to_review(a: Assessment, reason: str, **notes: str | None) -> Assessment:
    return a.model_copy(update={"status": Status.NEEDS_REVIEW, "confidence": 0.5, "reason": reason, **notes})


def _apply_amendments(a: Assessment, changes: list[LawEvent], case: ExtractedCase) -> Assessment:
    """Same section number, new wording: say which version the deciding date falls under. A lapsed ordinance is ignored."""
    if not changes or a.status in (*_TEXT_REPLACED, Status.NEEDS_REVIEW, Status.NOT_IN_FORCE):
        return a
    first, last = _deciding_dates(changes[0].law_type, case)
    if first is None:
        return _to_review(a, f"{a.act} {a.section} has been amended, and the date that decides which version applies was not found.")
    versions = [[e for e in changes if e.active_on(d)] for d in (first, last)]
    if versions[0] != versions[1]:
        return _to_review(a, f"{a.act} {a.section} changed between {first.isoformat()} and {last.isoformat()}, the dates of "
                             "the offence. Check which version applies to each act.")
    if not versions[0]:
        return a
    current = versions[0][-1]
    reason = f"{a.reason} Use the text as changed by {current.instrument} from {_day(current.event_date)}: {current.key_delta}"
    return a.model_copy(update={"reason": reason}) if current.verified else \
        _to_review(a, f"{reason} This record is awaiting lawyer sign-off.")


def _apply_state_law(a: Assessment, changes: list[LawEvent], case: ExtractedCase) -> Assessment:
    """A state can change a central Act for itself; those changes matter only in that state."""
    if not changes:
        return a
    code = state_code(case.state)
    if code is None:
        names = ", ".join(sorted({STATE_NAMES.get(e.jurisdiction, e.jurisdiction) for e in changes}))
        return _to_review(a, f"{a.reason} The state was not found, and this section was changed for {names}.")
    mine = [e for e in changes if e.jurisdiction == code]
    if not mine:
        return a
    first, last = _deciding_dates(mine[0].law_type, case)
    if first is None:
        return a.model_copy(update={"state_note": f"{STATE_NAMES[code]} has changed this section for itself. {mine[-1].key_delta}"})
    active = [e for e in mine if e.active_on(last)]
    if not active and mine[0].event_type == AMENDED:
        return a  # the all-India text applied in the state until its own amendment
    if not active:  # e.g. Uttar Pradesh had no section 438 at all before 6 June 2019
        return _to_review(a, f"{a.reason} {STATE_NAMES[code]} had its own position before {_day(mine[0].event_date)}; check it first.",
                          state_note=f"{STATE_NAMES[code]}: {mine[0].text_before}")
    current = active[-1]
    note = f"{STATE_NAMES[code]}: {current.key_delta} ({current.source_citation})"
    if (a.status in _TEXT_REPLACED or a.act in NEW_CRIMINAL_CODES) and current.event_date < TRANSITION_DATE:
        # The state changed the old section, and LexDiff has no ruling on whether that change outlived the old code.
        return a.model_copy(update={"state_note": f"{STATE_NAMES[code]} had its own version of {current.act} {current.section}. LexDiff "
                                                  f"has no ruling on whether it continues under the new code; check. {current.key_delta}"})
    if current.contested or not current.verified or active != [e for e in mine if e.active_on(first)]:
        return _to_review(a, f"{a.reason} {STATE_NAMES[code]} has its own version of this section; check it first.", state_note=note)
    return a.model_copy(update={"state_note": note})


def _court_weight(judgment: dict | None, case: ExtractedCase) -> str | None:
    """How much the ruling binds this case; None if that cannot be worked out."""
    if judgment is None or (judgment.get("court_level") != "SC" and not case.state):
        return None
    return binding_status(judgment.get("court_level"), judgment.get("state"), case.state)


def _apply_court_events(a: Assessment, rulings: list[LawEvent], case: ExtractedCase) -> Assessment:
    """Add what a court did to this section. The strongest live ruling wins: struck down, then stayed, then read down."""
    live = [e for e in rulings if e.end_date is None]
    if not live:
        return a
    e = min(live, key=lambda x: (COURT_EVENTS.index(x.event_type), -x.event_date.toordinal()))
    judgment = find_judgment(e.judgment_id)
    title = judgment["case_title"] if judgment else e.instrument
    ruling = f"{title}, {_day(e.event_date)}"
    if a.status in _TEXT_REPLACED:
        if a.status == Status.REPEALED:
            return a  # the section has gone altogether for these facts
        return a.model_copy(update={"court_note": f"{e.event_type} as {a.act} {a.section} in {ruling}. Check whether that carries over "
                                                  f"to {a.new_act} {a.new_section}."})
    if e.applies_to == FROM_JUDGMENT:
        first, last = _deciding_dates(e.law_type, case)
        if last is not None and last < e.event_date:
            return a  # the court limited its ruling to later facts
        if first is None or first < e.event_date:
            return _to_review(a, f"{a.reason} {e.event_type} in {ruling}, but only for later facts; the dates here do not settle it.",
                              court_label=e.event_type)
    weight = _court_weight(judgment, case)
    signed_off = e.verified and bool(judgment and judgment.get("verified"))
    note = f"{e.event_type} in {ruling}. {e.key_delta}" + ("" if signed_off else " Awaiting lawyer sign-off.")
    if weight == PERSUASIVE_ONLY:
        note += f" {judgment['court']}: not binding in {case.state}."
        if e.event_type == READ_DOWN:
            return a.model_copy(update={"court_note": note})
        return _to_review(a, f"{e.event_type} by the {judgment['court']} ({ruling}). Whether that holds in {case.state} is not "
                             "settled; check before relying on this section.", court_label=e.event_type, court_note=note)
    labels = {"court_label": e.event_type, "court_note": note, "sources": [*e.sources, *a.sources]}
    if e.event_type == STRUCK_DOWN:
        reach = "" if e.applies_to == FROM_JUDGMENT else ", and the ruling reaches back to the beginning"
        reason = f"{a.act} {a.section} was struck down in {ruling}{reach}. Do not rely on this section."
        if signed_off and weight:
            return a.model_copy(update={"status": Status.STRUCK_DOWN, "confidence": 0.95, "reason": reason,
                                        "key_delta": e.key_delta, **labels})
        return _to_review(a, reason, **labels)
    if e.event_type == STAYED or not signed_off or weight is None:
        effect = "has been stayed" if e.event_type == STAYED else "was read down"
        return _to_review(a, f"{a.reason} The section {effect} in {ruling}: check that it still covers these facts.", **labels)
    return a.model_copy(update=labels)


def _note_lighter_law(a: Assessment, index: LawIndex) -> Assessment:
    """Art. 20(1) stops a heavier penalty reaching back; it does not stop the accused benefiting from a lighter one."""
    if a.status != Status.OLD_LAW_APPLIES:
        return a
    row = index.transition(a.act, a.section)
    if row is None or row.penalty_change != "lighter":
        return a
    return a.model_copy(update={"benefit_note": f"The newer law may be lighter: {row.key_delta} The accused may be able to claim the "
                                                "benefit (T. Barai v. Henry Ah Hoe, 1982). LexDiff only flags this."})


def _charge_dates(case: ExtractedCase) -> dict[tuple[str, str], tuple[date, date]]:
    """The dates of each charge's own incidents, when the document gives several incidents and ties a section to every one.

    If the first or last incident has no section of its own, nothing is used: that incident could belong to any charge.
    """
    if case.offence_date is None or case.offence_end_date is None:
        return {}
    tied: dict[tuple[str, str], tuple[date, date]] = {}
    for c in case.citations:
        key = (normalize_act(c.act), normalize_section(c.section))
        if c.offence_date and key[0] in PENAL_ACTS:
            days = [c.offence_date, c.offence_end_date or c.offence_date, *tied.get(key, ())]
            tied[key] = (min(days), max(days))
    first, last = sorted((case.offence_date, case.offence_end_date))
    days = [d for pair in tied.values() for d in pair]
    return tied if days and min(days) == first and max(days) == last else {}


def _assess_charge(act: str, section: str, case: ExtractedCase, own: tuple[date, date], index: LawIndex) -> Assessment:
    """Assess a penal section on the dates of its own incidents instead of the whole period."""
    first, last = own
    dates = {"offence_date": first, "offence_end_date": last if last > first else None}
    a = assess_citation(act, section, case.model_copy(update=dates), index)
    when = f"the incident of {_day(first)}" if first == last else f"the incidents from {_day(first)} to {_day(last)}"
    return a.model_copy(update={**dates, "confidence": min(a.confidence, 0.85),
                                "reason": f"{a.reason} The document ties this charge to {when}; confirm that before you rely on it."})


def assess_case(case: ExtractedCase, index: LawIndex) -> list[Assessment]:
    """Assess every unique citation in the case, in document order."""
    seen: set[tuple[str, str]] = set()
    out: list[Assessment] = []
    own_dates = _charge_dates(case)
    for c in case.citations:
        key = (normalize_act(c.act), normalize_section(c.section))
        if key in seen:
            continue
        seen.add(key)
        out.append(_assess_charge(c.act, c.section, case, own_dates[key], index) if key in own_dates
                   else assess_citation(c.act, c.section, case, index))
    return out
