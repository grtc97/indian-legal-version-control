"""Step 1: extract case facts and citations from an uploaded document.

Primary path: Gemini Flash with structured output (response_schema).
Fallback: a regex extractor so the app still works if Gemini is unavailable;
it finds citations but not dates, so the engine will mark items Needs review.
"""
from __future__ import annotations

import io
import logging
import re

from .config import settings
from .gemini_client import fallback_reason
from .models import ExtractedCase, ExtractedCitation, TraceStep
from .prompts import EXTRACT_SYSTEM, EXTRACT_USER

log = logging.getLogger(__name__)

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def docx_to_text(data: bytes) -> str:
    """Gemini does not accept .docx, so convert to plain text first."""
    import docx  # python-docx

    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for r in t.rows:
            parts.append(" | ".join(c.text for c in r.cells))
    return "\n".join(parts)


def detect_mime(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf") or data[:4] == b"%PDF":
        return PDF
    if name.endswith(".docx"):
        return DOCX
    return "text/plain"


def document_text(filename: str, data: bytes) -> str:
    """Plain text of the document (used for redlines, export and the regex fallback)."""
    mime = detect_mime(filename, data)
    if mime == DOCX:
        try:
            return docx_to_text(data)
        except Exception:  # noqa: BLE001 - corrupt/empty .docx must not crash the request
            log.warning("DOCX text extraction failed for %s", filename)
            return ""
    if mime == PDF:
        try:
            from pypdf import PdfReader

            return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        except Exception:  # noqa: BLE001
            log.warning("PDF text extraction failed; Gemini will still read the PDF natively")
            return ""
    return data.decode("utf-8", errors="ignore")


def extract_with_gemini(filename: str, data: bytes, trace: list[str],
                        step: TraceStep | None = None) -> ExtractedCase:
    from google.genai import types

    from .gemini_client import generate

    mime = detect_mime(filename, data)
    if mime == PDF:
        doc_part = types.Part.from_bytes(data=data, mime_type=PDF)  # Gemini reads PDFs natively
    else:
        doc_part = document_text(filename, data)

    config = types.GenerateContentConfig(
        system_instruction=EXTRACT_SYSTEM,
        response_mime_type="application/json",
        response_schema=ExtractedCase,
        temperature=0,
    )
    resp = generate(settings.model_extract, [doc_part, EXTRACT_USER], config, trace, step)
    case = resp.parsed if isinstance(resp.parsed, ExtractedCase) else ExtractedCase.model_validate_json(resp.text)
    trace[-1] = f"Extraction (structured output): {trace[-1]}"
    return case


_ACT_PATTERN = (
    r"(Indian Penal Code(?:,\s*1860)?|IPC|Code of Criminal Procedure(?:,\s*1973)?|CrPC|Cr\.P\.C\.?|"
    r"Bharatiya Nyaya Sanhita(?:,\s*2023)?|BNS|Bharatiya Nagarik Suraksha Sanhita(?:,\s*2023)?|BNSS|"
    r"Indian Evidence Act(?:,\s*1872)?|Bharatiya Sakshya Adhiniyam(?:,\s*2023)?|BSA)"
)
_SEC = r"\d+[A-Z]?(?:\(\d+\))?"
_SECTIONS_OF_ACT = re.compile(
    rf"Sections?\s+({_SEC}(?:\s*(?:,|/|\band\b|,\s*and\b)\s*{_SEC})*)\s+of\s+the\s+" + _ACT_PATTERN)
_SECTION_SHORT = re.compile(rf"Section\s+({_SEC})\s+" + _ACT_PATTERN + r"\b")
_ARTICLE = re.compile(r"Article\s+(\d+[A-Z]?)\s+of\s+the\s+Constitution", re.I)
_INSTRUMENT = re.compile(r"(UGC\s+Uniform\s+Span\s+Period\s+Guidelines,?\s+2015|"
                         r"UGC\s+\(Redress(?:al)?\s+of\s+Grievances\s+of\s+Students\)\s+Regulations,?\s+20\d\d)")

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_DATE = rf"(\d{{1,2}}\s+(?:{_MONTHS})\s+\d{{4}})"
_DATE_RULES = {
    "offence_date": [rf"(?:offence|incident)[^.]{{0,80}}?(?:between|on|dated)\s+{_DATE}"],
    "fir_date": [rf"lodged\s+the\s+FIR\s+on\s+{_DATE}", rf"FIR.{{0,60}}?registered\s+on\s+{_DATE}",
                 rf"FIR.{{0,40}}?dated\s+{_DATE}"],
    "filing_date": [rf"filed\s+on\s+{_DATE}"],
}
_STATES = ["Maharashtra", "Bihar", "Uttar Pradesh", "Delhi", "Karnataka", "Rajasthan", "Goa"]


def _find_dates(text: str) -> dict:
    from datetime import datetime

    out = {}
    for field, patterns in _DATE_RULES.items():
        for p in patterns:
            if m := re.search(p, text, re.I):
                out[field] = datetime.strptime(m.group(1), "%d %B %Y").date()
                break
    if "filing_date" not in out:  # signature block: the last "Date:" line (case-sensitive)
        if found := re.findall(rf"\bDate:\s*{_DATE}", text):
            out["filing_date"] = datetime.strptime(found[-1], "%d %B %Y").date()
    return out


def extract_with_regex(text: str) -> ExtractedCase:
    """Deterministic fallback: citations, key dates and state from plain text."""
    text = re.sub(r"\s+", " ", text)
    cites: list[ExtractedCitation] = []

    def add(act: str, sec: str, ctx: str) -> None:
        sec = sec.strip().rstrip(",")
        if sec and not any(c.act == act and c.section == sec for c in cites):
            cites.append(ExtractedCitation(act=act, section=sec, context=ctx.strip()[:200]))

    for m in _SECTIONS_OF_ACT.finditer(text):
        for sec in re.split(r",|\band\b|/", m.group(1)):
            add(m.group(2), sec, m.group(0))
    for m in _SECTION_SHORT.finditer(text):
        add(m.group(2), m.group(1), m.group(0))
    for m in _ARTICLE.finditer(text):
        add("Constitution", f"Article {m.group(1)}", m.group(0))
    for m in _INSTRUMENT.finditer(text):
        add(m.group(1), "Regulations" if "Regulations" in m.group(1) else "N+2 Rule", m.group(0))
    state = next((s for s in _STATES if s in text), None)
    return ExtractedCase(citations=cites, state=state, **_find_dates(text))


def extract(filename: str, data: bytes, trace: list[str], step: TraceStep | None = None) -> ExtractedCase:
    try:
        return extract_with_gemini(filename, data, trace, step)
    except Exception as err:  # noqa: BLE001 - never crash the demo
        log.warning("Gemini extraction failed (%s); using regex fallback", err)
        trace.append("Extraction: regex fallback (Gemini unavailable)")
        if step is not None:
            step.model, step.status = None, "fallback"
            step.detail = f"{fallback_reason(err)}; regex extractor used"
        return extract_with_regex(document_text(filename, data))
