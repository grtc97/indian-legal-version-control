"""Export accepted redlines as a .docx redline report (new document, not an edited original).

Report layout:
1. Citation review table: every provision, its status, replacement and reason.
2. Accepted changes: replaced text in red strikethrough, new text in green underline,
   explanation and cited bare-Act sources. Unverified redlines are marked.
3. Section history: every recorded event behind each cited section, from both legislation and the courts.
4. Needs Lawyer Review: contested items the engine refused to decide (e.g. CrPC 438
   for a pre-July-2024 FIR under BNSS s.531(2)(a)), with the binding-court note.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone

from .models import Assessment, DocumentUpdate, HearingArgument, Redline, Status

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no DST; no tz database needed
REPORT_TYPES = {"redline": "Redline-Report", "tracked": "Tracked-Changes", "precedent": "Precedent-Brief"}
REPORT_HEADINGS = {"redline": "LexDiff redline report", "precedent": "LexDiff precedent brief"}
_MAX_SOURCE_CHARS = 60


def now_ist() -> datetime:
    """Reports are dated in Indian Standard Time (Cloud Run itself runs on UTC)."""
    return datetime.now(IST)


def source_slug(source_name: str | None) -> str:
    """'Bail Application (Sharma) final.pdf' -> 'Bail-Application-Sharma-final': safe on every OS, no extension."""
    stem = re.sub(r"\.(pdf|docx|txt)$", "", (source_name or "").strip(), flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-")
    return slug[:_MAX_SOURCE_CHARS].rstrip("-") or "Document"


def report_filename(report_type: str, source_name: str | None, when: datetime | None = None) -> str:
    """LexDiff_<Report-Type>_<Source-Document>_<YYYY-MM-DD>_<HHMM>.docx, time in IST.

    Example: LexDiff_Redline-Report_Bail-Application-Sharma-final_2026-11-21_0045.docx
    """
    when = when or now_ist()
    kind = REPORT_TYPES.get(report_type, REPORT_TYPES["redline"])
    return f"LexDiff_{kind}_{source_slug(source_name)}_{when:%Y-%m-%d_%H%M}.docx"

RED = (0xB0, 0x00, 0x20)
GREEN = (0x0B, 0x6E, 0x2E)
AMBER = (0x9A, 0x4D, 0x00)


def _small(d, text: str):
    """A 9-pt paragraph; safe for empty text (an empty paragraph has no runs to style)."""
    from docx.shared import Pt

    p = d.add_paragraph()
    if text:
        p.add_run(text).font.size = Pt(9)
    return p


def replacement_text(a: Assessment) -> str:
    """What to cite instead, in words that match the status. The newer section is named only when it really replaces the old one."""
    if a.court_label == Status.STRUCK_DOWN.value or a.status == Status.NOT_IN_FORCE:
        return "None: do not cite"
    if a.status == Status.OLD_LAW_APPLIES:
        return f"None: keep {a.act} {a.section}"
    if a.status == Status.REPEALED:
        return "None: no equivalent"
    if a.status == Status.NEEDS_REVIEW:
        return "Undecided: see reason"
    target = f"{a.new_act or ''} {a.new_section or ''}".strip()
    return target if target and a.status in (Status.RENUMBERED, Status.CHANGED) else "None needed"


def _add_histories(d, histories: dict[str, list[dict]]) -> None:
    """Every dated event behind each cited section: what the legislature did and what the courts did."""
    shown = {k: v for k, v in histories.items() if v}
    if not shown:
        return
    d.add_heading("Section history", level=1)
    for provision, events in shown.items():
        d.add_heading(provision, level=2)
        table = d.add_table(rows=1, cols=3)
        table.style = "Light Grid Accent 1"
        for cell, text in zip(table.rows[0].cells, ["Date", "Event", "What changed"], strict=True):
            cell.text = text
        for e in events:
            row = table.add_row().cells
            row[0].text = e["date"] + (f" to {e['end_date']}" if e["end_date"] else "")
            row[1].text = f"{e['provision']}: {e['type']}" + (f" ({e['state']} only)" if e["state"] else "") + f"\n{e['pillar']}"
            flags = [t for t, on in (("Not settled.", e["contested"]), ("Awaiting lawyer sign-off.", not e["verified"])) if on]
            row[2].text = " ".join([e["what"], f"Source: {e['source']}.", *flags])


def _add_previews(d, previews: list[Redline]) -> None:
    """'If the court applies the new code' wording for contested items: shown, never applied."""
    from docx.shared import RGBColor

    d.add_heading("If your court applies the new code (preview, not applied)", level=2)
    for r in previews:
        p = d.add_paragraph()
        old = p.add_run(r.original_text)
        old.font.strike, old.font.color.rgb = True, RGBColor(*RED)
        new = d.add_paragraph().add_run(r.suggested_text)
        new.font.underline, new.font.color.rgb = True, RGBColor(*GREEN)
        _small(d, r.verification_note or "")


def _add_review_section(d, items: list[Assessment], previews: list[Redline] | None = None) -> None:
    """Contested items: listed for the lawyer, never auto-changed."""
    from docx.shared import RGBColor

    d.add_heading("Needs Lawyer Review", level=1)
    if not items:
        d.add_paragraph("No contested items.")
        return
    d.add_paragraph("LexDiff did not change these citations. The law is unsettled or a required fact "
                    "is missing; decide before filing.")
    for a in items:
        d.add_heading(f"{a.act} {a.section}", level=2)
        d.add_paragraph(a.reason)
        for text in filter(None, (a.binding_note, a.court_note, a.state_note)):
            note = d.add_paragraph().add_run(text)
            note.font.bold, note.font.color.rgb = True, RGBColor(*AMBER)
        if a.sources:
            _small(d, "Source: " + "; ".join(a.sources))
    if previews:
        _add_previews(d, previews)


def _add_precedent_sections(d, precedent_title: str | None, updates: list[DocumentUpdate],
                            arguments: list[HearingArgument]) -> None:
    """Accepted precedent redlines and next-hearing arguments; blocked (unverified) cards are never exported."""
    from docx.shared import RGBColor

    updates = [u for u in updates if u.verified]
    arguments = [a for a in arguments if a.verified]
    if not updates and not arguments:
        return
    d.add_heading("Precedent Impact" + (f": {precedent_title}" if precedent_title else ""), level=1)
    if updates:
        d.add_heading("Petition updates (accepted)", level=2)
        for u in updates:
            d.add_heading(u.title, level=3)
            if u.original_text:
                old = d.add_paragraph().add_run(u.original_text)
                old.font.strike, old.font.color.rgb = True, RGBColor(*RED)
            new = d.add_paragraph().add_run(u.suggested_text)
            new.font.underline, new.font.color.rgb = True, RGBColor(*GREEN)
            _small(d, u.explanation)
            _small(d, "Authorities: " + "; ".join(u.authorities) + " · " + (u.verification_note or ""))
    if arguments:
        d.add_heading("Next-hearing oral arguments", level=2)
        for i, a in enumerate(arguments, 1):
            d.add_heading(f"{i}. {a.point_title}", level=3)
            for label, text in (("Submission", a.argument_script), ("Likely objection", a.anticipated_objection),
                                ("Rebuttal", a.rebuttal), ("Authority", a.authority_cited)):
                p = d.add_paragraph()
                p.add_run(f"{label}: ").bold = True
                p.add_run(text)


def _add_summary(d, assessments: list[Assessment], accepted: list[Redline],
                 updates: list[DocumentUpdate], arguments: list[HearingArgument]) -> None:
    """Review summary at the top: an audit record of what was checked and decided."""
    count = lambda status: sum(a.status == status for a in assessments)  # noqa: E731
    rows = [("Citations audited", len(assessments)),
            ("Changes accepted by counsel", len(accepted)),
            ("Accepted changes verified against the law data", f"{sum(r.verified for r in accepted)} of {len(accepted)}"),
            ("Needs lawyer review (not changed)", count(Status.NEEDS_REVIEW)),
            ("Old law still applies (kept)", count(Status.OLD_LAW_APPLIES)),
            ("Repealed / no equivalent", count(Status.REPEALED)),
            ("Struck down or not in force", count(Status.STRUCK_DOWN) + count(Status.NOT_IN_FORCE))]
    if updates or arguments:
        rows += [("Precedent updates accepted", sum(u.verified for u in updates)),
                 ("Next-hearing arguments", sum(a.verified for a in arguments))]
    d.add_heading("Review summary", level=1)
    table = d.add_table(rows=0, cols=2)
    table.style = "Light Grid Accent 1"
    for label, value in rows:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, str(value)


def build_report(title: str, assessments: list[Assessment], accepted: list[Redline],
                 previews: list[Redline] | None = None, precedent_title: str | None = None,
                 precedent_updates: list[DocumentUpdate] | None = None,
                 hearing_arguments: list[HearingArgument] | None = None, report_type: str = "redline",
                 histories: dict[str, list[dict]] | None = None) -> bytes:
    import docx
    from docx.shared import Pt, RGBColor

    d = docx.Document()
    d.add_heading(REPORT_HEADINGS.get(report_type, REPORT_HEADINGS["redline"]), level=0)
    d.add_paragraph(f"Document: {title}")
    d.add_paragraph(f"Generated: {now_ist():%d %B %Y, %H:%M} IST  |  Drafting assistance, not legal advice.")
    _add_summary(d, assessments, accepted, precedent_updates or [], hearing_arguments or [])

    d.add_heading("Citation review", level=1)
    table = d.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ["Provision", "Status", "Replacement", "Reason"], strict=True):
        cell.text = text
    for a in assessments:
        row = table.add_row().cells
        row[0].text = f"{a.act} {a.section}"
        row[1].text = a.status.value + (f"\nCourt: {a.court_label}" if a.court_label and a.court_label != a.status.value else "")
        row[2].text = replacement_text(a)
        row[3].text = "\n".join(filter(None, (a.reason, a.court_note, a.state_note, a.benefit_note)))

    d.add_heading("Accepted changes", level=1)
    if not accepted:
        d.add_paragraph("No changes accepted.")
    for r in accepted:
        d.add_heading(f"{r.act} {r.section}", level=2)
        p = d.add_paragraph()
        run = p.add_run(r.original_text)
        run.font.strike = True
        run.font.color.rgb = RGBColor(*RED)
        p2 = d.add_paragraph()
        run2 = p2.add_run(r.suggested_text)
        run2.font.underline = True
        run2.font.color.rgb = RGBColor(*GREEN)
        _small(d, r.explanation)
        if r.sources:
            _small(d, "Source: " + "; ".join(r.sources))
        if not r.verified:
            warn = d.add_paragraph().add_run(f"Not verified: {r.verification_note or 'check before filing'}")
            warn.font.size, warn.font.bold, warn.font.color.rgb = Pt(9), True, RGBColor(*AMBER)

    _add_histories(d, histories or {})
    _add_review_section(d, [a for a in assessments if a.status == Status.NEEDS_REVIEW], previews)
    _add_precedent_sections(d, precedent_title, precedent_updates or [], hearing_arguments or [])

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
