"""Law Diff Explainer: old vs new provision plus a plain-language explanation."""
from __future__ import annotations

import json
import logging

from .config import settings
from .data_store import ENACTED, REPEALED, REPLACED, STATE_NAMES, find_judgment, get_index
from .prompts import EXPLAIN_SYSTEM

log = logging.getLogger(__name__)


def history(act: str, section: str, state: str | None = None) -> list[dict]:
    """The section's timeline for the screen and the Word report, oldest first."""
    out = []
    for e in get_index().timeline(act, section, state):
        judgment = find_judgment(e.judgment_id) if e.judgment_id else None
        out.append({
            "date": e.event_date.isoformat(), "end_date": e.end_date.isoformat() if e.end_date else None,
            "pillar": "Precedent" if e.is_court else "Legislation", "type": e.event_type,
            "provision": f"{e.act} {e.section}",
            "successor": f"{e.successor_act} {e.successor_section}" if e.event_type == REPLACED else None,
            "state": None if e.national else STATE_NAMES.get(e.jurisdiction, e.jurisdiction),
            "instrument": e.instrument, "what": e.key_delta, "contested": e.contested,
            "court": judgment["court"] if judgment else None, "citation": judgment.get("citation") if judgment else None,
            "verified": e.verified and (judgment is None or bool(judgment.get("verified"))),
            "source": e.source_citation, "source_url": e.source_url,
        })
    return out


def diff(act: str, section: str, state: str | None = None) -> dict | None:
    """Old vs new text for a section that was replaced or repealed; one text plus its latest event otherwise."""
    index = get_index()
    row = index.find(act, section)
    if row is None:
        return None
    replaced = row.event_type in (REPLACED, REPEALED)
    own = [e for e in index.events_for(act, section) if e.national]
    latest = row if replaced or not own else own[-1]
    new = {"act": row.successor_act or None, "section": row.successor_section or None, "summary": row.text_after}
    return {
        "old": {"act": row.act, "section": row.section, "summary": row.text_before if replaced else row.text_after},
        "new": new if replaced else None,
        "change_category": latest.change_category or ("Valid" if latest.event_type == ENACTED else latest.event_type),
        "key_delta": latest.key_delta,
        "effective_from": latest.event_date.isoformat(),
        "source": latest.source_citation,
        "source_url": latest.source_url,
        "verified": latest.verified,
        "timeline": history(act, section, state),
    }


_EXPLAIN_CACHE: dict[tuple[str, str], dict] = {}  # successful Gemini explanations, per provision


def _curated(d: dict) -> dict:
    return {"explanation": f"- {d['key_delta']}\n- Source: {d['source']}", "model": "curated data",
            "diff": d, "cached": False}


def explain(act: str, section: str, allow_ai: bool = True) -> dict:
    """Gemini explanation of the diff (cached per provision); falls back to the curated key_delta. `allow_ai=False` spends nothing."""
    d = diff(act, section)
    if d is None:
        return {"explanation": "This provision is not in LexDiff's verified database yet.", "model": None}
    key = (d["old"]["act"], d["old"]["section"])  # IPC 379 and BNS 303(2) share one explanation
    if key in _EXPLAIN_CACHE:
        return {**_EXPLAIN_CACHE[key], "cached": True}
    if not allow_ai:
        return _curated(d) | {"sign_in_for_ai": True}
    try:
        from google.genai import types

        from .gemini_client import drafting_thinking, generate

        trace: list[str] = []
        resp = generate(settings.model_reason, json.dumps(d, indent=2),
                        types.GenerateContentConfig(system_instruction=EXPLAIN_SYSTEM, temperature=0.2,
                                                    thinking_config=drafting_thinking()), trace)
        text = (resp.text or "").strip()
        if not text:
            raise ValueError("empty Gemini response")
        _EXPLAIN_CACHE[key] = {"explanation": text, "model": trace[-1] if trace else None, "diff": d}
        return {**_EXPLAIN_CACHE[key], "cached": False}
    except Exception as err:  # noqa: BLE001 - the drawer must always show something
        log.warning("Explain fallback: %s", err)
        return _curated(d)
