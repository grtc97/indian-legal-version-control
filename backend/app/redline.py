"""Step 3: draft redlines for citations that must change.

Primary path: Gemini (reasoning model) with function calling to lookup_section.
Fallback: deterministic template redlines built from the law data, so the demo
works even without Gemini.
"""
from __future__ import annotations

import json
import logging
import re

from pydantic import BaseModel

from .config import settings
from .data_store import NEW_CRIMINAL_CODES, get_index, normalize_act, normalize_section
from .gemini_client import drafting_thinking, fallback_reason
from .lookup import lookup_section
from .models import Assessment, ExtractedCase, Redline, Status, TraceStep
from .prompts import REDLINE_SYSTEM
from .verify import reference_spans

log = logging.getLogger(__name__)

NEEDS_REDLINE = {Status.RENUMBERED, Status.CHANGED, Status.REPEALED}

_FULL_NAMES = {
    "BNS": "Bharatiya Nyaya Sanhita, 2023",
    "BNSS": "Bharatiya Nagarik Suraksha Sanhita, 2023",
    "BSA": "Bharatiya Sakshya Adhiniyam, 2023",
}


class _RedlineBatch(BaseModel):
    redlines: list[Redline]


def _context_for(case: ExtractedCase, a: Assessment) -> str:
    for c in case.citations:
        if c.section.replace(" ", "").upper().endswith(a.section.upper()):
            return c.context
    return f"Section {a.section} of the {a.act}"


def _key(a: Assessment) -> tuple[str, str]:
    return normalize_act(a.act), normalize_section(a.section)


def _join(items: list[str], conj: str = "and") -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {conj} " + items[-1]


def _ref_text(kind: str, act_code: str, act_name: str, sections: list[str], conj: str = "and") -> str:
    """A reference in the style it was written: 'Section(s) X of the <Act>', or short 'BNS X'.

    `conj` keeps the lawyer's meaning: "Section 438 or Section 439" stays an "or", never becomes "and".
    """
    if kind == "short":
        return f"{act_code} {_join(sections, conj)}"
    if conj == "or" and len(sections) > 1:
        return " or ".join(f"Section {sec}" for sec in sections) + f" of the {act_name}"
    return f"{'Section' if len(sections) == 1 else 'Sections'} {_join(sections)} of the {act_name}"


def rewrite_references(sentence: str, items: dict[tuple[str, str], Assessment]) -> str:
    """Rewrite, in place, every reference in `sentence` to a provision in `items`; keep everything else.

    Each section number stays bound to the act it is cited under ("Section 438 or Section 439 of the
    CrPC" becomes "Sections 482 and 483 of the BNSS"), letter case follows the original (headings in
    capitals stay in capitals), and provisions with no equivalent get an explicit [Remove: ...] note.
    """
    out, notes = sentence, []
    for ref in reversed(reference_spans(sentence)):
        hits = [items.get((ref.act, sec)) for sec in ref.sections]
        if not any(hits):
            continue
        keep = [raw for raw, hit in zip(ref.raw_sections, hits, strict=True) if hit is None]
        found = list({id(h): h for h in hits if h is not None}.values())  # unique, in order
        moved = [h for h in found if h.status != Status.REPEALED and h.new_section]
        removed = [h for h in found if all(h is not m for m in moved)]
        conj = "or" if re.search(r"\bor\b", sentence[ref.start:ref.end], re.IGNORECASE) else "and"
        parts = []
        if keep:
            parts.append(_ref_text(ref.kind, ref.act_text, ref.act_text, keep, conj))
        if moved:
            new_act = moved[0].new_act or ""
            parts.append(_ref_text(ref.kind, new_act, _FULL_NAMES.get(new_act, new_act), [h.new_section for h in moved], conj))
        replacement = f" {conj} ".join(parts)
        if sentence[ref.start:ref.end].isupper():
            replacement = replacement.upper()
        if removed:
            notes.insert(0, "[Remove: " + ", ".join(f"{h.act} {h.section}" for h in removed)
                         + " has no corresponding provision for these facts]")
        out = out[:ref.start] + replacement + out[ref.end:]
    out = re.sub(r"[ \t]{2,}", " ", out)
    return f"{out.rstrip()} {' '.join(notes)}" if notes else out


def template_redline(case: ExtractedCase, a: Assessment,
                     items: dict[tuple[str, str], Assessment] | None = None) -> Redline:
    """Deterministic redline: rewrite the statutory references in place, keep the lawyer's sentence.

    `items` are all provisions being changed in this document, so other mapped references in the same
    sentence are rewritten consistently (e.g. "Section 438 or Section 439" both move to the BNSS).
    """
    original = _context_for(case, a)
    if a.status == Status.REPEALED:
        suggested = f"[Remove or reframe: {a.act} {a.section} has no corresponding provision for these facts.] {original}"
    elif a.new_act not in NEW_CRIMINAL_CODES:  # regulations, guidelines, other instruments
        suggested = f"{a.new_act} ({a.new_section})"
    else:
        suggested = rewrite_references(original, items or {_key(a): a})
        if suggested == original:  # no recognisable reference in the sentence: say it explicitly
            new_name = _FULL_NAMES.get(a.new_act or "", a.new_act or "")
            suggested = f"{original} [Cite Section {a.new_section} of the {new_name} instead of {a.act} {a.section}]"
    return Redline(act=a.act, section=a.section, original_text=original, suggested_text=suggested,
                   explanation=a.key_delta or a.reason, sources=a.sources)


def gemini_redlines(case: ExtractedCase, items: list[Assessment], trace: list[str],
                    step: TraceStep | None = None) -> list[Redline]:
    """ONE batched Gemini call for every citation that must change (not one call per citation),
    so latency stays flat as documents grow. Gemini calls lookup_section as many times as it needs."""
    from google.genai import types

    from .gemini_client import generate

    decisions = [
        {"act": a.act, "section": a.section, "status": a.status.value, "new_act": a.new_act,
         "new_section": a.new_section, "reason": a.reason, "original_text": _context_for(case, a)}
        for a in items
    ]
    prompt = (
        "Decisions from the rules engine (do not change them):\n"
        + json.dumps(decisions, indent=2)
        + '\n\nReturn JSON: {"redlines": [{"act","section","original_text","suggested_text","explanation","sources"}]}'
    )
    config = types.GenerateContentConfig(
        system_instruction=REDLINE_SYSTEM,
        tools=[lookup_section],  # automatic function calling via the google-genai SDK
        # Two lookups (old + new) per citation; the SDK default of 10 model turns is too few for
        # long documents and would end the loop without a final answer.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            maximum_remote_calls=max(10, 2 * len(items) + 4)),
        temperature=0.2,
        thinking_config=drafting_thinking(),
    )
    resp = generate(settings.model_reason, prompt, config, trace, step)
    trace[-1] = f"Redlines (function calling: lookup_section): {trace[-1]}"
    return parse_redlines(resp.text or "")


def parse_redlines(text: str) -> list[Redline]:
    """Parse the model's JSON answer, tolerating code fences or prose around the JSON object."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("No JSON object in the redline response")
    return _RedlineBatch.model_validate_json(text[start:end + 1]).redlines


def _group_summary(group: list[Assessment]) -> str:
    """Fallback wording for a shared sentence with no recognisable reference."""
    kept = [a for a in group if a.status != Status.REPEALED and a.new_section]
    dropped = [a for a in group if a not in kept]
    parts = []
    if kept:
        new_act = kept[0].new_act or ""
        parts.append(_ref_text("list_then_act", new_act, _FULL_NAMES.get(new_act, new_act), [a.new_section for a in kept]))
    if dropped:
        parts.append("[Remove: " + ", ".join(f"{a.act} {a.section}" for a in dropped)
                     + " has no corresponding provision for these facts]")
    return " ".join(parts)


def template_redlines(case: ExtractedCase, items: list[Assessment]) -> list[Redline]:
    """One redline per sentence: citations that share a sentence (e.g. 'Sections 379, 506 and 377 of the
    IPC') are rewritten together, in place, instead of garbling it."""
    by_key = {_key(a): a for a in items}
    groups: dict[str, list[Assessment]] = {}
    for a in items:
        groups.setdefault(_context_for(case, a), []).append(a)
    out: list[Redline] = []
    for context, group in groups.items():
        if len(group) == 1:
            out.append(template_redline(case, group[0], by_key))
            continue
        suggested = rewrite_references(context, by_key)
        out.append(Redline(
            act=group[0].act, section=", ".join(a.section for a in group), original_text=context,
            suggested_text=suggested if suggested != context else _group_summary(group),
            explanation=" ".join(f"{a.act} {a.section}: {a.key_delta or a.reason}" for a in group),
            sources=sorted({src for a in group for src in a.sources}),
        ))
    return out


def preview_redlines(case: ExtractedCase, assessments: list[Assessment]) -> list[Redline]:
    """Wording IF the court applies the new code, for Needs-review citations that have a mapping.

    Deterministic (no Gemini): the engine refuses to choose for these citations (e.g. BNSS s.531(2)(a),
    where High Courts differ), so the lawyer sees what the change would look like before deciding.
    """
    items = [a for a in assessments if a.status == Status.NEEDS_REVIEW and a.new_act and a.new_section]
    return template_redlines(case, items) if items else []


def draft_redlines(case: ExtractedCase, assessments: list[Assessment], trace: list[str],
                   step: TraceStep | None = None) -> list[Redline]:
    items = [a for a in assessments if a.status in NEEDS_REDLINE]
    if step is not None:
        step.detail = f"{len(items)} citation(s) need a redline; drafted in one batched call"
    if not items:
        if step is not None:
            step.detail = "No citation needs a redline; Gemini not called"
        return []
    try:
        return gemini_redlines(case, items, trace, step)
    except Exception as err:  # noqa: BLE001 - never crash the demo
        log.warning("Gemini redlines failed (%s); using template redlines", err)
        trace.append("Redlines: deterministic templates (Gemini unavailable)")
        if step is not None:
            step.model, step.status, step.tool_calls = None, "fallback", []
            step.detail = f"{fallback_reason(err)}; deterministic template redlines used"
        get_index()  # make sure data is loaded
        return template_redlines(case, items)
