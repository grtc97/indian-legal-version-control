"""Gemini function-calling tool: look up a provision in LexDiff's versioned law data.

Gemini must call this before drafting, so every redline is built from verified
data (BigQuery / CSV) rather than model memory.
"""
from __future__ import annotations

from .data_store import get_index, normalize_act, normalize_section


def lookup_section(act: str, section: str) -> dict:
    """Look up an Indian statutory provision in LexDiff's verified law database.

    Args:
        act: Act name or code, e.g. "IPC", "BNS", "CrPC", "BNSS", "Indian Evidence Act".
        section: Section number as cited, e.g. "420", "41A", "303(2)".

    Returns:
        A dict with found (bool) and, when found: old/new act and section, summaries,
        the key change, the effective date and the source citation.
    """
    row = get_index().find(act, section)
    if row is None:
        return {"found": False, "act": normalize_act(act), "section": normalize_section(section),
                "message": "Not in LexDiff's verified database. Do not cite a replacement."}
    return {
        "found": True,
        "old_act": row.old_act, "old_section": row.old_section,
        "new_act": row.new_act or None, "new_section": row.new_section or None,
        "change_category": row.change_category,
        "old_summary": row.old_summary, "new_summary": row.new_summary,
        "key_delta": row.key_delta,
        "effective_from": row.effective_from.isoformat(),
        "source_citation": row.source_citation,
    }
