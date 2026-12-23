"""Accepted redlines as tracked changes in the lawyer's own Word file (their layout, their numbering, their fonts).

Each redline becomes the smallest possible edits ("482" -> "528", not the whole sentence), so several redlines that rewrite
the same sentence can sit side by side. A redline is placed whole or not at all, and whatever could not be placed is reported:
nothing is skipped silently. Covers paragraphs, tables and text boxes in the body; not headers, footers or footnotes.
"""
from __future__ import annotations

import copy
import io
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .data_store import normalize_act, normalize_section
from .extract import cited_sections
from .models import Redline

AUTHOR = "LexDiff"
AUTHOR_UNVERIFIED = "LexDiff (not verified)"
_SAME = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u00a0": " "})
_EDITABLE_PARENTS = {qn("w:p"), qn("w:hyperlink")}  # a run already inside someone else's tracked change is left alone


@dataclass(frozen=True)
class Edit:
    """Replace characters start..end of a paragraph with `text`."""
    start: int
    end: int
    text: str

    def clashes(self, other: Edit) -> bool:
        if self == other:
            return False
        if self.start == other.start:
            return True
        return self.start < other.end and other.start < self.end


@dataclass
class TrackedResult:
    content: bytes
    placed: list[Redline] = field(default_factory=list)
    unplaced: list[Redline] = field(default_factory=list)
    remaining: int = 0  # mentions of the changed sections still in the document, under their old number


def _collapse(text: str) -> tuple[str, list[int]]:
    """Text with simple quotes and single spaces, and the original position of each character (plus the end)."""
    out: list[str] = []
    where: list[int] = []
    for i, ch in enumerate(text.translate(_SAME)):
        ch = " " if ch.isspace() else ch
        if ch == " " and out and out[-1] == " ":
            continue
        out.append(ch)
        where.append(i)
    return "".join(out), [*where, len(text)]


def _small_edits(old: str, new: str) -> list[tuple[int, int, str]]:
    """Word-level differences between two sentences, trimmed of shared characters at both ends."""
    a, b = re.findall(r"\S+\s*", old), re.findall(r"\S+\s*", new)
    at = [0]
    for token in a:
        at.append(at[-1] + len(token))
    edits = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, [t.translate(_SAME) for t in b], autojunk=False).get_opcodes():
        if op == "equal":
            continue
        start, end, text = at[i1], at[i2], "".join(b[j1:j2])
        while end > start and text and old[end - 1] == text[-1] and not old[end - 1].isalnum():
            end, text = end - 1, text[:-1]
        while end > start and text and old[start] == text[0] and not text[0].isalnum():
            start, text = start + 1, text[1:]
        edits.append((start, end, text))
    return edits


def _characters(paragraph) -> list[tuple]:
    """(character, its XML element, offset in that element) for the visible text of one paragraph."""
    out = []
    for run in paragraph.iter(qn("w:r")):
        if next(run.iterancestors(qn("w:p"))) is not paragraph:
            continue  # belongs to a text box inside this paragraph, which is visited on its own
        for node in run:
            if node.tag == qn("w:t"):
                out += [(ch, node, i) for i, ch in enumerate(node.text or "")]
            elif node.tag in (qn("w:tab"), qn("w:br"), qn("w:cr")):
                out.append((" ", node, 0))
    return out


def _locate(text: str, redline: Redline) -> list[Edit] | None:
    """The redline's edits as positions in this paragraph; None if its sentence is not here."""
    page, where = _collapse(text)
    old = _collapse(redline.original_text)[0].strip()
    found = page.find(old) if old else -1
    if found < 0:
        return None
    new = re.sub(r"\s+", " ", redline.suggested_text).strip()
    return [Edit(where[found + s], where[found + e] if e == s else where[found + e - 1] + 1, t) for s, e, t in _small_edits(old, new)]


def _revision(tag: str, author: str, number: int):
    mark = OxmlElement(tag)
    mark.set(qn("w:id"), str(number))
    mark.set(qn("w:author"), author)
    mark.set(qn("w:date"), f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}")
    return mark


def _run_like(run, node):
    """A new run with the same formatting as `run`, holding `node`."""
    new = OxmlElement("w:r")
    if (style := run.find(qn("w:rPr"))) is not None:
        new.append(copy.deepcopy(style))
    new.append(node)
    return new


def _text_node(tag: str, text: str):
    node = OxmlElement(tag)
    node.text = text
    node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return node


def _split_at(paragraph, position: int) -> None:
    """Make sure a run starts at this character, so an edit can begin or end there."""
    chars = _characters(paragraph)
    if not 0 < position < len(chars):
        return
    _, node, offset = chars[position]
    run = node.getparent()
    first = [n for n in run if n.tag != qn("w:rPr")][0]
    if offset == 0 and node is first:
        return
    after = [n for n in node.itersiblings()]
    if offset:
        text = node.text
        node.text = text[:offset]
        node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        rest = _run_like(run, _text_node("w:t", text[offset:]))
    else:
        rest = _run_like(run, node)  # moves the node out of the old run
    for sibling in after:
        rest.append(sibling)
    run.addnext(rest)


def _apply(paragraph, edit: Edit, author: str, number: int) -> None:
    """One edit as a w:del of the old characters followed by a w:ins of the new ones."""
    _split_at(paragraph, edit.start)
    _split_at(paragraph, edit.end)
    chars = _characters(paragraph)
    runs = []
    for _, node, _ in chars[edit.start:edit.end]:
        if node.getparent() not in runs:
            runs.append(node.getparent())
    model = runs[0] if runs else chars[max(edit.start - 1, 0)][1].getparent()
    last = model
    for run in runs:
        deleted = _revision("w:del", author, number)
        run.addprevious(deleted)
        deleted.append(run)
        for node in run.findall(qn("w:t")):
            run.replace(node, _text_node("w:delText", node.text or ""))
        last = deleted
    if edit.text:
        inserted = _revision("w:ins", author, number + 1)
        inserted.append(_run_like(model, _text_node("w:t", edit.text)))
        if runs or edit.start:
            last.addnext(inserted)
        else:
            last.addprevious(inserted)


def _editable(chars: list[tuple], edits: list[Edit]) -> bool:
    touched = [c for e in edits for c in chars[max(e.start - 1, 0):e.end + 1]]
    return bool(touched) and all(node.getparent().getparent().tag in _EDITABLE_PARENTS for _, node, _ in touched)


def _remaining(paragraphs: list, placed: list[Redline]) -> int:
    """How often the document still cites a changed section by its old number, after the edits."""
    changed = {(normalize_act(r.act), normalize_section(r.section)) for r in placed}
    texts = ("".join(ch for ch, _, _ in _characters(p)) for p in paragraphs)
    return sum((normalize_act(act), normalize_section(sec)) in changed for t in texts for act, sec in cited_sections(t))


def apply_tracked_changes(data: bytes, accepted: list[Redline]) -> TrackedResult:
    """The same .docx with each accepted redline as tracked changes the lawyer can accept or reject in Word."""
    document = Document(io.BytesIO(data))
    paragraphs = list(document.element.body.iter(qn("w:p")))
    characters = [_characters(p) for p in paragraphs]
    planned: dict[int, dict[Edit, str]] = {}
    result = TrackedResult(b"")
    for redline in accepted:
        for n, chars in enumerate(characters):
            edits = _locate("".join(ch for ch, _, _ in chars), redline)
            if edits is None:
                continue
            here = planned.setdefault(n, {})
            if edits and _editable(chars, edits) and not any(e.clashes(other) for e in edits for other in here):
                author = AUTHOR if redline.verified else AUTHOR_UNVERIFIED
                for e in edits:
                    here.setdefault(e, author)
                result.placed.append(redline)
                break
        else:
            result.unplaced.append(redline)
    used = [int(i) for i in document.element.body.xpath("//w:ins/@w:id | //w:del/@w:id") if i.lstrip("-").isdigit()]
    number = max(used, default=0) + 1
    for n, edits in planned.items():
        for edit in sorted(edits, key=lambda e: e.start, reverse=True):  # right to left keeps earlier positions valid
            _apply(paragraphs[n], edit, edits[edit], number)
            number += 2
    result.remaining = _remaining(paragraphs, result.placed)
    out = io.BytesIO()
    document.save(out)
    result.content = out.getvalue()
    return result
