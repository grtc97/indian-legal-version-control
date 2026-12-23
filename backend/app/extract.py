"""Step 1: extract case facts and citations from an uploaded document.

Primary path: Gemini Flash with structured output (response_schema).
Fallback: a regex extractor so the app still works if Gemini is unavailable;
it reads common drafting styles only, and a date it cannot read makes the engine say Needs review.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime

from .config import settings
from .data_store import PENAL_ACTS, STATE_NAMES, normalize_act, normalize_section, state_code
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
    r"(Indian Penal Code(?:,?\s*1860)?|I\.?P\.?C\b\.?|Code of Criminal Procedure(?:,?\s*1973)?|Cr\.?\s?P\.?\s?C\b\.?|"
    r"Bharatiya Nyaya Sanhita(?:,?\s*2023)?|Bharatiya Nagarik Suraksha Sanhita(?:,?\s*2023)?|BNSS\b|BNS\b|"
    r"Indian Evidence Act(?:,?\s*1872)?|Evidence Act(?:,?\s*1872)?|Bharatiya Sakshya Adhiniyam(?:,?\s*2023)?|BSA\b|IEA\b|"
    r"Information Technology Act(?:,?\s*2000)?|I\.?T\.? Act(?:,?\s*2000)?)"
)
_SEC = r"\d+[A-Z]{0,2}(?:\((?:\d+|[a-z]{1,3})\))*"
_SEC_WORD = r"(?i:\bsections?|\bsecs?\.|\bss?\.|\bu/ss?\.?)"
_JOIN = rf"\s*(?:,\s*and\b|,\s*or\b|,|/|&|\band\b|\bor\b|\bread\s+with\b|\br/w\b\.?)\s*(?:{_SEC_WORD}\s*)?"
# "Sections 420 and 406 of the IPC", "Section 420 IPC", "u/s 420/406 r/w 34 IPC", "Section 438 or Section 439 of the Code of ..."
_CITATION = re.compile(rf"{_SEC_WORD}\s*({_SEC}(?:{_JOIN}{_SEC})*)\s+(?:of\s+)?(?:the\s+)?" + _ACT_PATTERN)
_CITATION_ANY_CASE = re.compile(_CITATION.pattern, re.I)  # headings in capitals
_ARTICLE = re.compile(r"Article\s+(\d+[A-Z]?)\s+of\s+the\s+Constitution", re.I)
_INSTRUMENT = re.compile(r"(UGC\s+Uniform\s+Span\s+Period\s+Guidelines,?\s+2015|"
                         r"UGC\s+\(Redress(?:al)?\s+of\s+Grievances\s+of\s+Students\)\s+Regulations,?\s+20\d\d)")

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_NUMERIC_DATE = re.compile(r"(?<![\d./-])(\d{1,2})([./-])(\d{1,2})\2(\d{4})(?![\d/-])")
_WORDED_DATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?({_MONTHS})\b,?(\s+\d{{4}})?", re.I)
_DATE = rf"(\d{{1,2}}\s+(?:{_MONTHS})\s+\d{{4}})"
# Every date after "offence/incident ... on|between|from|dated": ranges, lists and repeated incidents.
_DAY_MONTH = rf"\d{{1,2}}\s+(?:{_MONTHS})"
_DATE_LIST = (rf"({_DAY_MONTH}(?:\s+\d{{4}})?(?:\s*(?:,\s*and|,|and|to|till|until)\s+{_DAY_MONTH}(?:\s+\d{{4}})?)*)"
              r"(\s*(?:to|till|until)\s+(?:date|now|today|the\s+present)\b|\s+onwards\b)?")
_OFFENCE_DATES = re.compile(rf"\b(?:offence|incident)s?\b([^.]{{0,80}}?)\b(?:between|from|on|dated)\s+{_DATE_LIST}", re.I)
# The date first: "On 3 May 2024 the accused committed an offence", "On 3 May 2024 the incident took place".
_LEADING_OFFENCE_DATE = re.compile(
    rf"\b(?:between|from|on)\s+{_DATE_LIST}([^.;]{{0,60}}?)\b(?:committed\s+(?:an?|the)\s+(?:said\s+)?offences?"
    r"|(?:offence|incident)s?\b[^.;]{0,40}?\b(?:occurred|took\s+place|happened|(?:was|were)\s+committed))", re.I)
_OTHER_STEP = re.compile(r"\b(?:arrest|cogni[sz]ance|notice|complain|order|remand|charge|statement|bail)", re.I)
# Form-style labels: "Date of offence: ...", "Offence date - ...". "Date of registration of offence" is a different date.
_LABEL_END = r"\s*[:|\-\u2013\u2014]?\s*"
_EVENT = r"(?:offence|incident|occurrence)s?"
_LABELLED_OFFENCE = re.compile(
    rf"\b(?:dates?(?:\s+(?:and|&)\s+(?:time|place))?\s+of\s+(?:the\s+)?(?:alleged\s+)?(?:commission\s+of\s+(?:the\s+)?)?(?:alleged\s+)?{_EVENT}"
    rf"|{_EVENT}\s+dates?){_LABEL_END}(?:(?:between|from|on|is|was)\s+)?{_DATE_LIST}", re.I)
# "Date:" is the signature date only when no other label stands before it.
_OTHER_DATE_LABEL = re.compile(r"\b(?:offence|incident|occurrence|FIR|registration|complaint|arrest|hearing|order|birth)\s+$", re.I)
_NOT_OFFENCE_DATE = re.compile(r"\b(?:FIR|registered|lodged|reported|filed)\b", re.I)
_DATE_RULES = {
    "fir_date": [rf"lodged\s+the\s+FIR\s+on\s+{_DATE}", rf"registered\s+the\s+FIR\s+on\s+{_DATE}",
                 rf"FIR.{{0,60}}?registered\s+on\s+{_DATE}",
                 rf"FIR.{{0,40}}?dated\s+{_DATE}",
                 rf"\b(?:date\s+of\s+(?:registration\s+of\s+)?(?:the\s+)?FIR|FIR\s+date){_LABEL_END}{_DATE}"],
    "filing_date": [rf"filed\s+on\s+{_DATE}", rf"\b(?:date\s+of\s+filing|filing\s+date){_LABEL_END}{_DATE}"],
}
_STATE = re.compile(rf"\b(?:{'|'.join(STATE_NAMES.values())})\b", re.I)


def _plain_dates(text: str) -> str:
    """One date format for the rules below: '18.08.2024' (day first) and '18th August, 2024' -> '18 August 2024'."""
    def numeric(m: re.Match) -> str:
        try:
            d = date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
        except ValueError:
            return m.group(0)
        return f"{d.day} {d:%B %Y}"

    text = _NUMERIC_DATE.sub(numeric, text)
    return _WORDED_DATE.sub(lambda m: f"{int(m.group(1))} {m.group(2).title()}{m.group(3) or ''}", text)


def _offence_dates(text: str) -> tuple[list[date], bool]:
    """Every offence date in the text, and whether the offence is said to be still continuing."""
    found: list[date] = []
    continuing = False
    narrative = [(dates, ongoing) for gap, dates, ongoing in _OFFENCE_DATES.findall(text)
                 # A date inside the gap means the later one belongs to something else: "Date of offence: 1 May 2024, complaint dated ..."
                 if not _NOT_OFFENCE_DATE.search(gap) and not re.search(_DAY_MONTH, gap, re.I)]
    narrative += [(dates, ongoing) for dates, ongoing, gap in _LEADING_OFFENCE_DATE.findall(text)
                  if not (_NOT_OFFENCE_DATE.search(gap) or _OTHER_STEP.search(gap) or re.search(_DAY_MONTH, gap, re.I))]
    for dates, ongoing in [*narrative, *_LABELLED_OFFENCE.findall(text)]:
        continuing = continuing or bool(ongoing)
        year = ""
        # Right to left, so "28 June to 5 July 2024" gives June the same year.
        for day_month, own_year in reversed(re.findall(rf"({_DAY_MONTH})(?:\s+(\d{{4}}))?", dates, re.I)):
            year = own_year or year
            try:
                found.append(datetime.strptime(f"{day_month} {year}", "%d %B %Y").date())
            except ValueError:
                log.warning("Ignoring an unreadable offence date in the document")
    return found, continuing


def _find_dates(text: str) -> dict:
    out = {}
    for field, patterns in _DATE_RULES.items():
        for p in patterns:
            if m := re.search(p, text, re.I):
                out[field] = datetime.strptime(m.group(1), "%d %B %Y").date()
                break
    if "filing_date" not in out:  # signature block: the last "Date:" line (case-sensitive)
        signed = [m.group(1) for m in re.finditer(rf"\bDate:\s*{_DATE}", text) if not _OTHER_DATE_LABEL.search(text[:m.start()][-20:])]
        if signed:
            out["filing_date"] = datetime.strptime(signed[-1], "%d %B %Y").date()
    offence, continuing = _offence_dates(text)
    if continuing:
        # Still continuing: it runs up to this document. Without that date the end is unknown, so report nothing.
        offence = [*offence, out["filing_date"]] if "filing_date" in out else []
    if offence:
        out["offence_date"] = min(offence)
        out["offence_end_date"] = max(offence) if max(offence) > min(offence) else None
    return out


# ---------- several incidents: which section belongs to which date ----------

_SENTENCE_END = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")
_FULL_DATE = re.compile(rf"\b{_DAY_MONTH}\s+\d{{4}}\b", re.I)
_NOT_PAIRED = re.compile(r"\b(?:between|from|to)\s+\d|\b(?:till|until|since|onwards?|respectively|continu\w+)\b", re.I)
_NEARBY = 600  # characters: about one paragraph
Tied = dict[tuple[str, str], tuple[date, date]]  # (act, section) -> first and last date of its incidents


def _to_date(text: str) -> date | None:
    try:
        return datetime.strptime(" ".join(text.split()), "%d %B %Y").date()
    except ValueError:
        return None


def _penal_keys(m: re.Match) -> list[tuple[str, str]]:
    act = normalize_act(m.group(2))
    return [(act, normalize_section(s)) for s in re.findall(_SEC, m.group(1), re.I)] if act in PENAL_ACTS else []


def _pairs(sentence: str) -> list[tuple[list, set[date]]]:
    """(sections, dates) groups in one sentence. "420 on 3 May and 506 on 20 August" gives two; anything less clear is one group."""
    dates = set(_offence_dates(sentence)[0])
    cites = [(m.start(), keys) for m in _CITATION_ANY_CASE.finditer(sentence) if (keys := _penal_keys(m))]
    if not dates or not cites:
        return []
    marks = sorted([(pos, "section", keys) for pos, keys in cites]
                   + [(m.start(), "date", d) for m in _FULL_DATE.finditer(sentence) if (d := _to_date(m.group())) in dates],
                   key=lambda mark: mark[0])
    kinds = [kind for _, kind, _ in marks]
    alternate = len(marks) == 2 * len(dates) and all(a != b for a, b in zip(kinds, kinds[1:], strict=False))
    if len(dates) > 1 and alternate and not _NOT_PAIRED.search(sentence):
        couples = [sorted(marks[i:i + 2], key=lambda mark: mark[1]) for i in range(0, len(marks), 2)]  # date first, then section
        return [(section[2], {day[2]}) for day, section in couples]
    return [([k for _, keys in cites for k in keys], dates)]


def charge_dates(text: str) -> Tied:
    """Sections the document itself ties to an incident, when it describes several. `text` has gone through `_plain_dates`.

    Empty unless every incident has its own section: an incident left over could be a repeat of any of the charges.
    """
    found, continuing = _offence_dates(text)
    if continuing or len(set(found)) < 2:
        return {}
    tied: Tied = {}
    for sentence in _SENTENCE_END.split(text):
        for keys, dates in _pairs(sentence):
            for key in keys:
                known = {*dates, *tied.get(key, ())}
                tied[key] = (min(known), max(known))
    return tied if _covered(found, tied) else {}


def _covered(found: list[date], tied: Tied) -> bool:
    return all(any(first <= d <= last for first, last in tied.values()) for d in found)


def _is_near(text: str, key: tuple[str, str], day: date) -> bool:
    """The section and the date stand in the same passage, with no other date between them."""
    dates = [(m.start(), _to_date(m.group())) for m in _FULL_DATE.finditer(text)]
    for m in _CITATION_ANY_CASE.finditer(text):
        if key in _penal_keys(m):
            before = [d for pos, d in dates if m.start() - _NEARBY < pos < m.start()]
            after = [d for pos, d in dates if m.end() <= pos < m.end() + _NEARBY]
            if day in (*before[-1:], *after[:1]):
                return True
    return False


def confirm_charge_dates(case: ExtractedCase, text: str) -> ExtractedCase:
    """Keep the dates Gemini tied to a section only where the document's own text bears them out. Dropping one is always safe."""
    proposed = [c for c in case.citations if c.offence_date]
    if not proposed:
        return case
    flat = _plain_dates(re.sub(r"\s+", " ", text))
    found, continuing = _offence_dates(flat)
    read = charge_dates(flat)
    kept: Tied = {}
    for c in proposed:
        key = (normalize_act(c.act), normalize_section(c.section))
        first, last = sorted((c.offence_date, c.offence_end_date or c.offence_date))
        agrees = read[key] == (first, last) if key in read else _is_near(flat, key, first) and _is_near(flat, key, last)
        if key[0] in PENAL_ACTS and agrees:
            kept[key] = (first, last)
    if continuing or not _covered(found, kept):
        kept = {}
    log.info("Kept %d of %d incident dates tied to a section", len(kept), len(proposed))
    return case.model_copy(update={"citations": [_with_dates(c, kept) for c in case.citations]})


def _with_dates(c: ExtractedCitation, tied: Tied) -> ExtractedCitation:
    first, last = tied.get((normalize_act(c.act), normalize_section(c.section)), (None, None))
    return c.model_copy(update={"offence_date": first, "offence_end_date": last if last != first else None})


def cited_sections(text: str) -> list[tuple[str, str]]:
    """(act, section) for every citation in the text, repeats included."""
    return [(m.group(2), sec) for m in _CITATION_ANY_CASE.finditer(text) for sec in re.findall(_SEC, m.group(1), re.I)]


def extract_with_regex(text: str) -> ExtractedCase:
    """Deterministic fallback: citations, key dates and state from plain text."""
    text = re.sub(r"\s+", " ", text)
    cites: list[ExtractedCitation] = []

    def add(act: str, sec: str, ctx: str) -> None:
        sec = sec.strip().rstrip(",")
        if sec and not any(c.act == act and c.section == sec for c in cites):
            cites.append(ExtractedCitation(act=act, section=sec, context=ctx.strip()[:200]))

    for m in _CITATION.finditer(text):
        for sec in re.findall(_SEC, m.group(1)):
            add(m.group(2), sec, m.group(0))
    for m in _ARTICLE.finditer(text):
        add("Constitution", f"Article {m.group(1)}", m.group(0))
    for m in _INSTRUMENT.finditer(text):
        add(m.group(1), "Regulations" if "Regulations" in m.group(1) else "N+2 Rule", m.group(0))
    state = _STATE.search(text)
    flat = _plain_dates(text)
    tied = charge_dates(flat)
    return ExtractedCase(citations=[_with_dates(c, tied) for c in cites], state=STATE_NAMES[state_code(state.group(0))] if state else None,
                         **_find_dates(flat))


def extract(filename: str, data: bytes, trace: list[str], step: TraceStep | None = None) -> ExtractedCase:
    try:
        case = extract_with_gemini(filename, data, trace, step)
        return confirm_charge_dates(case, document_text(filename, data)) if any(c.offence_date for c in case.citations) else case
    except Exception as err:  # noqa: BLE001 - never crash the demo
        log.warning("Gemini extraction failed (%s); using regex fallback", err)
        trace.append("Extraction: regex fallback (Gemini unavailable)")
        if step is not None:
            step.model, step.status = None, "fallback"
            step.detail = f"{fallback_reason(err)}; regex extractor used"
        return extract_with_regex(document_text(filename, data))
