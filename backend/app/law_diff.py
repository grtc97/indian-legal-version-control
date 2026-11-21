"""Law Diff Explainer: old vs new provision plus a plain-language explanation."""
from __future__ import annotations

import json
import logging

from .config import settings
from .data_store import get_index
from .prompts import EXPLAIN_SYSTEM

log = logging.getLogger(__name__)


def diff(act: str, section: str) -> dict | None:
    row = get_index().find(act, section)
    if row is None:
        return None
    return {
        "old": {"act": row.old_act, "section": row.old_section, "summary": row.old_summary},
        "new": {"act": row.new_act or None, "section": row.new_section or None, "summary": row.new_summary},
        "change_category": row.change_category,
        "key_delta": row.key_delta,
        "effective_from": row.effective_from.isoformat(),
        "source": row.source_citation,
        "source_url": row.source_url,
        "verified": row.verified,
    }


_EXPLAIN_CACHE: dict[tuple[str, str], dict] = {}  # successful Gemini explanations, per provision


def _curated(d: dict) -> dict:
    return {"explanation": f"- {d['key_delta']}\n- Source: {d['source']}", "model": "curated data",
            "diff": d, "cached": False}


def explain(act: str, section: str) -> dict:
    """Gemini explanation of the diff (cached per provision); falls back to the curated key_delta."""
    d = diff(act, section)
    if d is None:
        return {"explanation": "This provision is not in LexDiff's verified database yet.", "model": None}
    key = (d["old"]["act"], d["old"]["section"])  # IPC 379 and BNS 303(2) share one explanation
    if key in _EXPLAIN_CACHE:
        return {**_EXPLAIN_CACHE[key], "cached": True}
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
