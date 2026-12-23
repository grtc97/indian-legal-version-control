"""Case watch: tell an advocate when the law behind a saved case has changed.

Only what is needed to compare is saved: a label the advocate types, the state, the case's dates, the cited sections and judgments,
and optional topic words. Never the document, its text, its file name or the parties. Alerts appear when the advocate opens
LexDiff; nothing is e-mailed.
"""
from __future__ import annotations

import logging
import secrets
from datetime import date

from pydantic import BaseModel, Field, field_validator

from . import goodlaw, store
from .applicability import assess_case
from .data_store import get_index, normalize_act, normalize_section
from .export_docx import now_ist
from .models import ExtractedCase, ExtractedCitation
from .precedent_engine import match_precedents
from .signoffs import event_fingerprint

log = logging.getLogger(__name__)
WATCHES = "watches"
MAX_WATCHES = 200


class TooManyWatches(Exception):
    pass


class WatchedSection(BaseModel):
    act: str = Field(min_length=1, max_length=120)
    section: str = Field(min_length=1, max_length=80)
    offence_date: date | None = None  # only when the document ties this charge to its own incident
    offence_end_date: date | None = None


class NewWatch(BaseModel):
    """What the browser sends. Unknown fields (such as a citation's sentence) are dropped, not stored."""
    label: str = Field(min_length=1, max_length=80)
    state: str | None = Field(None, max_length=60)
    offence_date: date | None = None
    offence_end_date: date | None = None
    fir_date: date | None = None
    filing_date: date | None = None
    sections: list[WatchedSection] = Field(min_length=1, max_length=150)
    judgments: list[str] = Field(default_factory=list, max_length=60)  # names or citations of the judgments relied on
    topics: str = Field("", max_length=200)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        if not (v := " ".join(v.split())):
            raise ValueError("Give the case a label")
        return v

    @field_validator("judgments")
    @classmethod
    def _short(cls, v: list[str]) -> list[str]:
        return [j.strip()[:160] for j in v if j.strip()]


def _case(w: dict) -> ExtractedCase:
    citations = [ExtractedCitation(act=s["act"], section=s["section"], context="", offence_date=s.get("offence_date"),
                                   offence_end_date=s.get("offence_end_date")) for s in w["sections"]]
    return ExtractedCase(state=w["state"], citations=citations,
                         **{k: w[k] for k in ("offence_date", "offence_end_date", "fir_date", "filing_date")})


def _snapshot(w: dict) -> dict[str, dict]:
    """Everything in today's records that touches this case: key -> {mark, title, detail, source_url}. A changed mark is an alert."""
    index, case, out = get_index(), _case(w), {}
    for a in assess_case(case, index):
        to = f"{a.new_act} {a.new_section}" if a.new_act and a.new_section else ""
        out[f"answer:{a.act} {a.section}"] = {
            "mark": f"{a.status.value}|{to}|{a.court_label or ''}",
            "title": f"{a.act} {a.section}: {a.status.value}{f' ({to})' if to else ''}",
            "detail": a.reason, "source_url": None}
    for s in w["sections"]:
        for e in index.timeline(s["act"], s["section"], w["state"]):
            out[f"event:{e.event_id}"] = {
                "mark": event_fingerprint(e), "title": f"{e.act} {e.section}: {e.event_type.lower()}, {e.event_date:%d %B %Y}",
                "detail": e.key_delta, "source_url": e.source_url}
    for c in goodlaw.check_text(" ; ".join(w["judgments"]), w["state"]).warnings:
        out[f"judgment:{c.id}"] = {"mark": f"{c.effect}|{c.by_title}", "title": f"{c.case_title}: {c.effect.lower()}",
                                   "detail": f"{c.by_title}, {c.by_date:%d %B %Y}. {c.point}", "source_url": c.source_url}
    for m in match_precedents(case, f"{w['topics']} ; {' ; '.join(w['judgments'])}"):
        out[f"order:{m.judgment_id}"] = {"mark": m.binding_status, "title": f"{m.case_title}, {m.decision_date:%d %B %Y}",
                                         "detail": m.binding_note, "source_url": m.source_url}
    return out


def _alerts(w: dict, now: dict[str, dict]) -> list[dict]:
    """What is new or different since the advocate last marked the case as read."""
    alerts = []
    for key, item in now.items():
        kind, before = key.split(":")[0], w["seen"].get(key)
        if before == item["mark"] or (kind == "answer" and before is None):
            continue
        what = {"answer": "Answer changed", "event": "New change to a section", "judgment": "Judgment no longer safe to cite",
                "order": "New binding judgment"}[kind]
        if before is not None and kind == "event":
            what = "Record corrected"
        alerts.append({"kind": what, "title": item["title"], "detail": item["detail"], "source_url": item["source_url"],
                       "before": before.split("|")[0] if before and kind == "answer" else None})
    return alerts


def _view(w: dict) -> dict:
    fields = ("id", "label", "state", "offence_date", "offence_end_date", "fir_date", "filing_date", "sections", "judgments", "topics",
              "saved_on", "checked_on")
    return {k: w[k] for k in fields} | {"alerts": _alerts(w, _snapshot(w))}


def add(username: str, new: NewWatch) -> dict:
    w = new.model_dump(mode="json")
    sections = {}
    for s in w["sections"]:
        key = (normalize_act(s["act"]), normalize_section(s["section"]))
        dates = {k: s[k] for k in ("offence_date", "offence_end_date") if s.get(k)}
        sections.setdefault(key, {"act": key[0], "section": key[1], **dates})
    today = now_ist().date().isoformat()
    w |= {"id": secrets.token_hex(6), "sections": list(sections.values()), "saved_on": today, "checked_on": today}
    w["seen"] = {k: v["mark"] for k, v in _snapshot(w).items()}
    with store.change(WATCHES) as data:
        mine = data.setdefault(username, [])
        if len(mine) >= MAX_WATCHES:
            raise TooManyWatches
        mine.append(w)
    return _view(w)


def mine(username: str) -> list[dict]:
    """The user's watched cases, those with alerts first, then the newest."""
    views = [_view(w) for w in reversed(store.read(WATCHES).get(username, []))]
    return sorted(views, key=lambda v: not v["alerts"])


def mark_read(username: str, watch_id: str) -> dict | None:
    with store.change(WATCHES) as data:
        w = next((w for w in data.get(username, []) if w["id"] == watch_id), None)
        if w is None:
            return None
        w["seen"] = {k: v["mark"] for k, v in _snapshot(w).items()}
        w["checked_on"] = now_ist().date().isoformat()
        return _view(w)


def remove(username: str, watch_id: str) -> bool:
    with store.change(WATCHES) as data:
        before = data.get(username, [])
        data[username] = [w for w in before if w["id"] != watch_id]
        return len(data[username]) < len(before)


def remove_all(username: str) -> None:
    """When an account is removed, its watched cases go too."""
    with store.change(WATCHES) as data:
        data.pop(username, None)
