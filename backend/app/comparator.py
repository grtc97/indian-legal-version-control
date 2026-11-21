"""Jurisdiction Comparator: deterministic state table + a grounded Gemini drafting note.

The comparison matrix always comes straight from data/state_comparator.json.
Gemini (reasoning model) only writes a short "Drafting Impact Summary": what to
rewrite in grounds and prayers when a draft moves from one state to the other.
It is given only the two states' JSON records and must not add sections that are
not in them. Results are cached in memory per (from, to, data version).
"""
from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from time import perf_counter

from .config import DATA_DIR, settings
from .prompts import COMPARATOR_SYSTEM

log = logging.getLogger(__name__)
COMPARATOR_FILE = DATA_DIR / "state_comparator.json"


class UnknownState(ValueError):
    """Raised when a state code is not in the comparator data."""


class _Fallback(Exception):
    """Carries the curated summary out of the cached function without caching it."""

    def __init__(self, summary: str):
        super().__init__(summary)
        self.summary = summary


def load_comparator() -> dict:
    """The hand-verified comparison data (deterministic; no model involved)."""
    return json.loads(COMPARATOR_FILE.read_text(encoding="utf-8"))


def _data_version(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]


def checklist(data: dict, from_state: str, to_state: str) -> list[str]:
    """Hand-written drafting checklist for one direction (e.g. BR_UP), from state_comparator.json."""
    return list(data.get("drafting", {}).get(f"{from_state}_{to_state}", []))


def _fallback_summary(data: dict, from_state: str, to_state: str) -> str:
    """Curated checklist as text, used when Gemini is unavailable."""
    names = data["states"]
    head = f"Moving a draft from {names[from_state]['state']} to {names[to_state]['state']}:"
    return "\n".join([head, *(f"- {d}" for d in checklist(data, from_state, to_state))])


def _prompt(data: dict, from_state: str, to_state: str) -> str:
    records = {"from": data["states"][from_state], "to": data["states"][to_state],
               "offence": data.get("offence"), "as_of": data.get("as_of"),
               "curated_checklist": checklist(data, from_state, to_state)}
    return ("A lawyer has a draft prepared under the FROM state's law and must file it in the TO state.\n"
            "Use ONLY these records:\n" + json.dumps(records, indent=2, ensure_ascii=False))


@lru_cache(maxsize=16)
def _cached_summary(from_state: str, to_state: str, version: str) -> tuple[str, str | None, int]:
    """(summary, model, latency_ms). Cached per state pair and data version."""
    data = load_comparator()
    start = perf_counter()
    try:
        from google.genai import types

        from .gemini_client import drafting_thinking, generate

        trace: list[str] = []
        resp = generate(settings.model_reason, _prompt(data, from_state, to_state),
                        types.GenerateContentConfig(system_instruction=COMPARATOR_SYSTEM, temperature=0.2,
                                                    thinking_config=drafting_thinking()), trace)
        text = (resp.text or "").strip()
        if not text:
            raise ValueError("empty Gemini response")
        return text, (trace[-1] if trace else settings.model_reason), int((perf_counter() - start) * 1000)
    except Exception as err:  # noqa: BLE001 - the comparator must always answer
        log.warning("Comparator summary fallback (%s)", err)
        raise _Fallback(_fallback_summary(data, from_state, to_state)) from err


def drafting_impact(from_state: str, to_state: str) -> dict:
    """Gemini Drafting Impact Summary for moving a draft between two states (cached)."""
    data = load_comparator()
    from_state, to_state = from_state.upper(), to_state.upper()
    for code in (from_state, to_state):
        if code not in data["states"]:
            raise UnknownState(code)
    if from_state == to_state:
        raise UnknownState("from_state and to_state must differ")

    version = _data_version(data)
    hits_before = _cached_summary.cache_info().hits
    try:
        summary, model, latency_ms = _cached_summary(from_state, to_state, version)
    except _Fallback as fb:  # not cached, so Gemini is retried on the next request
        return {"from_state": from_state, "to_state": to_state, "summary": fb.summary,
                "checklist": checklist(data, from_state, to_state),
                "model": None, "grounded_on": COMPARATOR_FILE.name, "cached": False, "latency_ms": 0,
                "status": "fallback"}
    return {"from_state": from_state, "to_state": to_state, "summary": summary,
            "checklist": checklist(data, from_state, to_state), "model": model,
            "grounded_on": COMPARATOR_FILE.name, "cached": _cached_summary.cache_info().hits > hits_before,
            "latency_ms": latency_ms, "status": "ok"}
