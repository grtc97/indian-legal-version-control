"""Lawyer sign-off of law records.

A sign-off is stored beside the law data, never inside it, and is tied to a fingerprint of the exact record the lawyer saw. If the
record (or the judgment behind it) changes later, the fingerprint no longer matches and the sign-off lapses by itself.
Every decision is also kept in a log, so a withdrawn or replaced sign-off can still be traced.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace

from . import store
from .auth import User
from .data_store import (
    COURT_EVENTS,
    NOT_IN_FORCE,
    STATE_NAMES,
    LawEvent,
    LawIndex,
    base_index,
    base_judgment,
    base_treatments,
    refresh_signoffs,
)
from .export_docx import now_ist

SIGNOFFS, LOG = "signoffs", "signoff_log"
APPROVED, CHANGES = "approved", "changes"
_SIGN_FIELDS = ("verified", "verified_by", "verified_on")


def _fingerprint(*parts: dict | None) -> str:
    clean = [{k: str(v) for k, v in (p or {}).items() if k not in _SIGN_FIELDS} for p in parts]
    return hashlib.sha256(json.dumps(clean, sort_keys=True).encode()).hexdigest()[:16]


def event_fingerprint(e: LawEvent) -> str:
    return _fingerprint(asdict(e), base_judgment(e.judgment_id) if e.judgment_id else None)


def _approved(saved: dict, record_id: str, fingerprint: str) -> dict | None:
    s = saved.get(record_id)
    return s if s and s["decision"] == APPROVED and s["fingerprint"] == fingerprint else None


def with_signoffs(index: LawIndex) -> LawIndex:
    """The law data with valid sign-offs applied. The judgment behind a signed event counts as signed too."""
    saved = store.read(SIGNOFFS)
    if not saved:
        return index
    events, judgments = [], set()
    for e in index.events:
        if s := _approved(saved, e.event_id, event_fingerprint(e)):
            e = replace(e, verified=True, verified_by=s["name"], verified_on=s["on"][:10])
            judgments |= {e.judgment_id} - {""}
        events.append(e)
    return LawIndex(events=events, source=index.source, signed_judgments=frozenset(judgments))


def signed_treatments() -> list[dict]:
    saved = store.read(SIGNOFFS)
    return [t | {"verified": True} if _approved(saved, t["id"], _fingerprint(t)) else t for t in base_treatments()]


# ---------- the review list ----------

def _priority(kind: str, e: LawEvent | None) -> int:
    """What could do most harm if wrong comes first."""
    if kind == "treatment" or e.event_type in COURT_EVENTS or e.event_type == NOT_IN_FORCE or not e.national:
        return 1
    return 2 if e.change_category == "Changed" or e.event_type != "Replaced" else 3


def _state_of(saved: dict, record_id: str, fingerprint: str, in_file: bool) -> dict:
    s = saved.get(record_id)
    if s and s["fingerprint"] == fingerprint:
        return {"state": "signed" if s["decision"] == APPROVED else "changes", "by": s["name"], "on": s["on"][:10], "note": s["note"]}
    if in_file:
        return {"state": "signed", "by": None, "on": None, "note": ""}
    return {"state": "lapsed" if s else "waiting", "by": s["name"] if s else None, "on": s["on"][:10] if s else None, "note": ""}


def _event_item(e: LawEvent, saved: dict) -> dict:
    judgment = base_judgment(e.judgment_id) if e.judgment_id else None
    mark = event_fingerprint(e)
    to = f"{e.successor_act} {e.successor_section}" if e.successor_act else None
    return {"id": e.event_id, "fingerprint": mark, "kind": "law", "priority": _priority("law", e), "act": e.act,
            "heading": f"{e.act} {e.section}", "event": e.event_type, "to": to, "category": e.change_category, "title": e.title,
            "date": e.event_date.isoformat(), "end_date": e.end_date.isoformat() if e.end_date else None,
            "state_only": None if e.national else STATE_NAMES.get(e.jurisdiction, e.jurisdiction),
            "before": e.text_before, "after": e.text_after, "change": e.key_delta, "penalty_change": e.penalty_change,
            "applies_to": e.applies_to.replace("_", " "), "contested": e.contested, "source": e.source_citation, "source_url": e.source_url,
            "judgment": {k: judgment.get(k) for k in ("case_title", "citation", "case_number", "court", "bench", "decision_date",
                                                      "holding_summary", "source_url")} if judgment else None,
            **_state_of(saved, e.event_id, mark, e.verified)}


def _treatment_item(t: dict, saved: dict) -> dict:
    mark = _fingerprint(t)
    return {"id": t["id"], "fingerprint": mark, "kind": "treatment", "priority": _priority("treatment", None), "act": "Judgments",
            "heading": t["case_title"], "event": t["effect"], "to": t["by"]["case_title"], "category": "", "title": t["citation"] or "",
            "date": t["by"]["date"], "end_date": None, "state_only": None, "before": "", "after": "", "change": t["point"],
            "penalty_change": "", "applies_to": "", "contested": False, "source": t["by"]["case_title"],
            "source_url": t["by"]["source_url"],
            "judgment": None, **_state_of(saved, t["id"], mark, bool(t.get("verified")))}


def review_list() -> list[dict]:
    saved = store.read(SIGNOFFS)
    items = [_event_item(e, saved) for e in base_index().events] + [_treatment_item(t, saved) for t in base_treatments()]
    return sorted(items, key=lambda i: i["priority"])  # stable: the data file's order within each priority


class StaleRecord(Exception):
    """The record changed after the lawyer opened it."""


def decide(record_id: str, decision: str, fingerprint: str, note: str, lawyer: User) -> dict:
    """Sign a record off, ask for a change, or withdraw an earlier decision. Returns the record's new review entry."""
    item = next((i for i in review_list() if i["id"] == record_id), None)
    if item is None:
        raise KeyError(record_id)
    if item["fingerprint"] != fingerprint:
        raise StaleRecord
    entry = {"decision": decision, "fingerprint": fingerprint, "note": note.strip(), "username": lawyer.username, "name": lawyer.name,
             "on": now_ist().isoformat(timespec="seconds")}
    with store.change(LOG) as history:  # the log first: a decision without a trace is worse than a trace without a decision
        history.setdefault(record_id, []).append(entry)
    with store.change(SIGNOFFS) as saved:
        if decision in (APPROVED, CHANGES):
            saved[record_id] = entry
        else:
            saved.pop(record_id, None)
    refresh_signoffs()
    return next(i for i in review_list() if i["id"] == record_id)
