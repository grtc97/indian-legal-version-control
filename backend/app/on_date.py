"""Ask by date: what did a section say on a given day?

Deterministic, from the law records only. It answers which text was in force that day. Which law governs a case also depends on the
offence, FIR and filing dates, so that question stays with the Applicability Engine, and the answer says so.
"""
from __future__ import annotations

from datetime import date

from . import law_diff
from .data_store import (
    AMENDED,
    COURT_EVENTS,
    ENACTED,
    NOT_IN_FORCE,
    ORDINANCE,
    REPEALED,
    REPLACED,
    STATE_NAMES,
    LawEvent,
    find_judgment,
    get_index,
    normalize_act,
    normalize_section,
    state_code,
)

IN_FORCE, NOT_YET, ENDED, NEVER, STRUCK = "In force", "Not yet in force", "No longer in force", "Not brought into force", "Struck down"


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _provision(act: str, section: str, text: str) -> dict:
    return {"act": act, "section": section, "text": text}


def _base_answer(own: list[LawEvent], end: LawEvent | None, start: LawEvent | None, day: date) -> dict:
    """Status, text and the counterpart in the other code, from the all-India events. `start` brought the section in, `end` ended it."""
    out: dict = {"status": IN_FORCE, "text": "", "instead": None, "known_from": None}
    if start and day < start.event_date:
        old = _provision(start.act, start.section, start.text_before) if start.event_type == REPLACED else None
        return out | {"status": NOT_YET, "instead": old, "headline": f"Not yet in force. It took effect on {_day(start.event_date)}."}
    if end and day >= end.event_date:
        new = _provision(end.successor_act, end.successor_section, end.text_after) if end.event_type == REPLACED else None
        what = f"replaced by {end.successor_act} {end.successor_section}" if new else "repealed with no equivalent"
        return out | {"status": ENDED, "text": end.text_before, "instead": new,
                      "headline": f"No longer in force: {what} from {_day(end.event_date)}."}
    changes = [e for e in own if e.event_type in (ENACTED, AMENDED, ORDINANCE) and e.active_on(day)]
    if changes:
        latest = changes[-1]
        text = latest.text_before if latest.text_after == "Unchanged." else latest.text_after
        return out | {"text": text, "known_from": latest.event_date, "headline": f"In force on {_day(day)}."}
    if start:
        return out | {"text": start.text_after, "known_from": start.event_date, "headline": f"In force on {_day(day)}."}
    upcoming = next((e for e in own if e.event_type in (AMENDED, ORDINANCE) and e.event_date > day), end)
    return out | {"text": upcoming.text_before if upcoming else "", "headline": f"In force on {_day(day)}, as far as LexDiff's records go."}


def _court_notes(events: list[LawEvent], day: date) -> list[str]:
    notes = []
    for e in events:
        judgment = find_judgment(e.judgment_id) or {}
        name = judgment.get("case_title") or e.instrument
        if e.end_date and day >= e.end_date:
            notes.append(f"{e.event_type} on {_day(e.event_date)} in {name}; that ended on {_day(e.end_date)}.")
        elif e.event_date <= day:
            notes.append(f"{e.event_type} on {_day(e.event_date)} in {name}: {e.key_delta}")
        else:
            reach = ("The court limited its ruling to later facts." if e.applies_to == "from_judgment"
                     else "Such a ruling normally reaches back to earlier facts too.")
            notes.append(f"After this date: {e.event_type.lower()} on {_day(e.event_date)} in {name}. {reach}")
    return notes


def answer(act: str, section: str, day: date, state: str | None = None) -> dict:
    index = get_index()
    code, sec, region = normalize_act(act), normalize_section(section), state_code(state)
    asked = {"act": code, "section": sec, "date": day.isoformat(), "state": STATE_NAMES.get(region) if region else None}
    own = index.events_for(code, sec)
    national = [e for e in own if e.national]
    start = index.predecessor(code, sec) or next((e for e in national if e.event_type == ENACTED), None)
    end = next((e for e in reversed(national) if e.event_type in (REPLACED, REPEALED)), None)
    if not national and start is None:
        near = sorted({e.successor_section for e in index.subsections_of(code, sec)}
                      | {e.section for e in index.events if e.key[0] == code and e.key[1].startswith(sec + "(")})
        return {"found": False, "asked": asked, "suggestions": near}

    out = _base_answer(national, end, start, day)
    known_from = out.pop("known_from")
    notes: list[str] = []
    if never := next((e for e in national if e.event_type == NOT_IN_FORCE and e.active_on(day)), None):
        out |= {"status": NEVER, "text": never.text_after, "headline": "Enacted, but not in force on this date."}
        notes.append(never.key_delta)
    courts = [e for e in own if e.event_type in COURT_EVENTS and (e.national or e.jurisdiction == region)]
    notes += _court_notes(courts, day)
    if struck := next((e for e in courts if e.event_type == "Struck down" and e.national and e.active_on(day)), None):
        headline = f"Already struck down on {_day(day)}. Do not rely on it."
        if struck.end_date:  # e.g. IPC 309: struck down in 1994, held valid again in 1996
            headline = f"Struck down on {_day(day)}, but a later ruling reversed that on {_day(struck.end_date)}. Check both rulings."
        out |= {"status": STRUCK, "headline": headline}

    others = [e for e in own if not e.national and not e.is_court]
    for e in (e for e in others if e.jurisdiction == region):
        when = "From" if e.event_date <= day else "Later, from"
        notes.append(f"{STATE_NAMES[region]}: {when.lower()} {_day(e.event_date)}, {e.key_delta}")
    if elsewhere := sorted({STATE_NAMES.get(e.jurisdiction, e.jurisdiction) for e in others if e.jurisdiction != region}):
        notes.append(f"LexDiff also has separate records for {', '.join(elsewhere)}. Choose the state if your case is there.")
    if out["status"] == IN_FORCE and known_from is None:
        notes.append(f"The text is as it stood just before {_day(end.event_date)}." if end else "LexDiff has no start date for this text.")
        notes.append("LexDiff has not recorded this section's earlier amendments. Check them if your date is well before that.")
    used = [e for e in (start, end, *national, *courts) if e]
    if any(not e.verified for e in used):
        notes.append("A lawyer has not signed off this record yet.")
    if any(e.contested for e in used):
        notes.append("Courts have not settled part of this. Check the current position.")
    if out["status"] in (NOT_YET, ENDED) or (end and out["status"] == IN_FORCE):
        notes.append("This is the text in force that day. Which law governs a case also depends on its offence, FIR and filing dates.")
    history = [h | {"after_date": h["date"] > day.isoformat()} for h in law_diff.history(code, sec, state)]
    main = end or start or national[-1]
    return {"found": True, "asked": asked, **out, "title": main.title, "notes": list(dict.fromkeys(notes)), "timeline": history,
            "source": main.source_citation, "source_url": main.source_url}
