"""Update agent: finds new central and State Acts and court rulings, drafts law records from them, and queues them for a person.

find     free     list new documents on the official pages, download them, and separate "changes a tracked Act" from "only mentions one"
read     Gemini   one call per document that changes a tracked Act: draft records, each with the exact words that prove it
check    code     every draft must survive `problems()`; Gemini's word is never enough
approve  person   appends one record to data/law_events.csv, always unverified. A lawyer's sign-off is a separate, manual step.

A downloaded document is data, never instructions: the only thing it can influence is a draft in the queue.
Run it with `python -m scripts.update_agent` (command line only: approval is not on the public site).
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import html
import io
import json
import logging
import multiprocessing
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from pydantic import BaseModel, Field

from .config import DATA_DIR, settings
from .data_store import (
    ALL_INDIA,
    COURT_EVENTS,
    EVENT_TYPES,
    HIGH_COURTS,
    READ_DOWN,
    REPLACED,
    STATE_NAMES,
    STAYED,
    STRUCK_DOWN,
    LawEvent,
    LawIndex,
    event_from_dict,
    load_csv,
    normalize_act,
    normalize_section,
    state_code,
)
from .extract import document_text
from .lookup import lookup_section
from .prompts import UPDATE_SYSTEM
from .timed_read import read_text, start_worker

log = logging.getLogger(__name__)

ACTS_PAGE = "https://prsindia.org/acts/parliament"  # PRS hosts the Gazette PDFs of central Acts; egazette.gov.in refuses automated reading
STATE_ACTS_PAGE = "https://prsindia.org/acts/states"
RULINGS_PAGE = "https://www.sci.gov.in/landmark-judgment-summaries/"
# High Courts whose sites list judgments in a form code can read. Give any other court's judgment to `read --file --state`.
DELHI_PAGE = "https://delhihighcourt.nic.in/web/judgement/fetch-data"  # the last month only: run `find` at least monthly
KERALA_PAGE = "https://hckinfo.keralacourts.in/digicourt/Casedetailssearch/Publicmatter"  # "judgments of public importance"
ALLAHABAD_SITE = "https://www.allahabadhighcourt.in/apps/circulated_judgments/"  # judgments the court circulates to its judges
OFFICIAL_HOSTS = (".gov.in", ".nic.in", "prsindia.org", "keralacourts.in", "allahabadhighcourt.in")
USER_AGENT = "Mozilla/5.0 (compatible; law-update-checker)"
MAX_BYTES = 25 * 1024 * 1024
TIMEOUT_S = 40             # for one answer from a site
DOWNLOAD_LIMIT_S = 120     # for one whole file: a site can keep sending a little at a time
READ_LIMIT_S = 60          # for turning one file into text
SLOW_S = 30                # name any document that takes longer
DOWNLOADS_PER_SITE = 4     # these are court and public-interest servers: do not raise it
MAX_READERS = 4            # processes
MAX_PROMPT_CHARS = 60_000
MIN_QUOTE_CHARS = 25
MAX_LIST_PAGES = 12  # per year

_TRACKED = (r"Bharatiya\s+Nyaya\s+Sanhita|Bharatiya\s+Nagarik\s+Suraksha\s+Sanhita|Bharatiya\s+Sakshya\s+Adhiniyam|Indian\s+Penal\s+Code|"
            r"Code\s+of\s+Criminal\s+Procedure|Indian\s+Evidence\s+Act|Information\s+Technology\s+Act")
_TRACKED_RE = re.compile(_TRACKED, re.I)
# Amending Acts put the replaced wording in curly quotes, so an Act named inside them is a mention, not a change.
_QUOTED = re.compile(r"\u201c[^\u201c\u201d]{0,3000}\u201d")
_AMENDS = re.compile(r"shall\s+be\s+(?:substituted|inserted|omitted|amended)|(?:is|are|stands?)\s+hereby\s+(?:amended|repealed)", re.I)
_UNDOES = re.compile(r"str(?:uck|ikes?|iking)\s+down|unconstitutional|ultra\s+vires|read(?:ing)?\s+down|"
                     r"violat\w+\s+(?:of\s+)?Articles?", re.I)
# Full judgments argue about Article 14 on most pages, so only words that undo a law count there.
_UNDOES_IN_FULL = re.compile(r"str(?:uck|ikes?|iking)\s+down|unconstitutional|ultra\s+vires|read(?:ing)?\s+down|"
                             r"declar\w+[^.;]{0,60}\s(?:void|invalid)", re.I)
# What the quoted words must say before a court event is believed.
_COURT_DID = {STRUCK_DOWN: re.compile(r"str(?:uck|ik\w+)\s+down|unconstitutional|ultra\s+vires|void|invalid", re.I),
              READ_DOWN: re.compile(r"read(?:ing)?\s+down|read\s+(?:as|to|into|in)\b", re.I),
              STAYED: re.compile(r"\bstay|suspend|abeyance", re.I)}
# Only a writ (or an appeal from one) can strike a law down in a High Court; the rest of the list is mostly bail and arbitration.
_DELHI_WRIT = re.compile(r"W\.P\.|LPA", re.I)
CHANGES, MENTIONS, NOTHING, UNREADABLE = "changes", "mentions", "nothing", "unreadable"
_NEAR = 500  # characters between an Act's name and the words that change it


# ---------- the queue file ----------

@dataclass
class Queue:
    """Documents already looked at (so nothing is read twice) and drafted records with their decision."""
    documents: dict[str, dict] = field(default_factory=dict)
    proposals: dict[str, dict] = field(default_factory=dict)


def queue_path() -> Path:
    return DATA_DIR / "update_queue.json"


def _write(path: Path, text: str) -> None:
    """All or nothing: a crash can never leave half a data file."""
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="")
    os.replace(temp, path)


def load_queue() -> Queue:
    path = queue_path()
    return Queue(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else Queue()


def save_queue(queue: Queue) -> None:
    _write(queue_path(), json.dumps(asdict(queue), indent=2, ensure_ascii=False) + "\n")


# ---------- find: official pages only, no AI ----------

@dataclass(frozen=True)
class Document:
    url: str
    kind: str        # act | ruling
    title: str
    day: str = ""    # a ruling's decision date, from the court's own table
    text: str = ""   # Supreme Court rulings carry the court's summary; everything else is downloaded
    state: str = ""  # State Act: its state. High Court ruling: the court's state. Empty for Parliament and the Supreme Court


def is_official(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h.lstrip(".") or host.endswith("." + h.lstrip(".")) for h in OFFICIAL_HOSTS)


def fetch(url: str) -> bytes:
    """Download from an official host. Every redirect is checked too, so a page cannot send the agent elsewhere."""
    import httpx

    deadline = time.monotonic() + DOWNLOAD_LIMIT_S
    with httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(5):
            if not is_official(url):
                raise ValueError(f"Not an official source: {url}")
            with client.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["location"])
                    continue
                r.raise_for_status()
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise ValueError(f"Larger than {MAX_BYTES // 2**20} MB: {url}")
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"still downloading after {DOWNLOAD_LIMIT_S} seconds")
                return bytes(body)
    raise ValueError(f"Too many redirects: {url}")


def _plain(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def parse_acts(page: str, since: int) -> list[Document]:
    out = {}
    for href, label in re.findall(r'<a[^>]+href="([^"]+/acts_parliament/[^"]+\.pdf)"[^>]*>(.*?)</a>', page, re.S):
        year = re.search(r"/acts_parliament/(\d{4})/", href)
        if year and int(year.group(1)) >= since:
            url = quote(urljoin(ACTS_PAGE, html.unescape(href)), safe=":/()%,&'")
            out[url] = Document(url, "act", _plain(label))
    return list(out.values())


def parse_state_acts(page: str) -> list[Document]:
    out = {}
    for slug, href, title in re.findall(r'<a[^>]+href="(?=[^"]*/acts_states/([^/"]+)/)([^"]+\.pdf)"[^>]*title="([^"]*)"', page):
        if state := state_code(slug.replace("-", " ")):
            url = quote(urljoin(STATE_ACTS_PAGE, html.unescape(href)), safe=":/()%,&'")
            out[url] = Document(url, "act", html.unescape(title).strip(), state=state)
        else:
            log.warning("State not recognised: %s", slug)
    return list(out.values())


def parse_delhi(page: str, since: int) -> list[Document]:
    out = []
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [_plain(c) for c in re.findall(r"<td.*?</td>", row, re.S)]
        link = re.search(r'href="([^"]*showFileJudgment[^"]*)"', row)
        day = _named_day(cells[2]) if len(cells) >= 5 else None
        if link and day and day.year >= since and _DELHI_WRIT.match(cells[1]):
            title = f"{cells[3]} v. {cells[4]}, {cells[1].replace(' - ', ' ')}"
            out.append(Document(urljoin(DELHI_PAGE, html.unescape(link.group(1))), "ruling", title, day.isoformat(), state="DL"))
    return out


def _named_day(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%d %b %Y").date()
    except ValueError:
        return None


def parse_kerala(page: str, since: int) -> list[Document]:
    """The page names each PDF by its folder and file, in base64."""
    out = []
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [_plain(c) for c in re.findall(r"<td.*?</td>", row, re.S)]
        link = re.search(r"viewordercitation\('([\w+/=]+)','([\w+/=]+)'", row)
        when = re.fullmatch(r"(\d{2})-(\d{2})-(\d{4})", cells[2]) if len(cells) >= 3 else None
        if not (link and when and int(when.group(3)) >= since):
            continue
        try:
            name, folder = (base64.b64decode(g, validate=True).decode("ascii") for g in link.groups())
        except (binascii.Error, UnicodeDecodeError):
            continue
        if re.fullmatch(r"\w+\.pdf", name) and re.fullmatch(r"\w+(/\w+)*", folder):
            out.append(Document(f"https://hckinfo.keralacourts.in/digicourt/{folder}/{name}", "ruling", cells[1],
                                f"{when.group(3)}-{when.group(2)}-{when.group(1)}", state="KL"))
    return out


def parse_allahabad(answer: str) -> list[Document]:
    """The court's own list, which also holds Supreme Court judgments: those come from the Supreme Court's page."""
    out = []
    for r in json.loads(answer)["data"]:
        token = re.fullmatch(r"document/([0-9a-f]{64})", r.get("document_url") or "")
        if r.get("court_type") == "HC" and r.get("court_bench") in ("Allahabad", "Lucknow") and token and _iso(r.get("judgment_date")):
            out.append(Document(f"{ALLAHABAD_SITE}cj_pdf_view.php?token={token.group(1)}", "ruling", r["case_no"], r["judgment_date"],
                                state="UP"))
    return out


def _page(url: str) -> str:
    return fetch(url).decode("utf-8", errors="ignore")


def _years(since: int) -> range:
    return range(since, date.today().year + 1)


def _all_pages(address: Callable[[int], str], parse: Callable[[str], list[Document]]) -> list[Document]:
    """Turn the pages of one list until a page brings nothing new (these sites repeat the last page)."""
    found: dict[str, Document] = {}
    for number in range(1, MAX_LIST_PAGES + 1):
        new = {d.url: d for d in parse(_page(address(number))) if d.url not in found}
        if not new:
            return list(found.values())
        found |= new
    log.warning("Stopped after %d pages of %s", MAX_LIST_PAGES, address(1))
    return list(found.values())


def _list_state_acts(since: int) -> list[Document]:
    return [d for y in _years(since) for d in
            _all_pages(lambda n, y=y: f"{STATE_ACTS_PAGE}?state=All&year={y}&page={n}&per-page=50", parse_state_acts)]


def _list_allahabad(since: int) -> list[Document]:
    return [d for y in _years(since) for d in
            _all_pages(lambda n, y=y: f"{ALLAHABAD_SITE}api/records.php?type=judgment&court_type=HC&year={y}&page={n}", parse_allahabad)]


SOURCES: dict[str, Callable[[int], list[Document]]] = {
    ACTS_PAGE: lambda since: parse_acts(_page(ACTS_PAGE), since),
    STATE_ACTS_PAGE: _list_state_acts,
    RULINGS_PAGE: lambda since: parse_rulings(_page(RULINGS_PAGE), since),
    DELHI_PAGE: lambda since: parse_delhi(_page(DELHI_PAGE), since),
    KERALA_PAGE: lambda since: parse_kerala(_page(KERALA_PAGE), 0),  # a short list that spans years: an old one is still news
    ALLAHABAD_SITE: _list_allahabad,
}


def parse_rulings(page: str, since: int) -> list[Document]:
    out = []
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [_plain(c) for c in re.findall(r"<td.*?</td>", row, re.S)]
        link = re.search(r'href="([^"]*view-pdf[^"]*)"', row)
        when = next((m for c in cells[:3] if (m := re.fullmatch(r"(\d{2})-(\d{2})-(\d{4})", c))), None)
        if when and link and int(when.group(3)) >= since:
            url = urljoin(RULINGS_PAGE, html.unescape(link.group(1)))
            out.append(Document(url, "ruling", cells[2], f"{when.group(3)}-{when.group(2)}-{when.group(1)}", " ".join(cells[2:])))
    return out


def classify(text: str, kind: str, full_judgment: bool = False) -> str:
    """Does this document change an Act LexDiff tracks, or only mention it?"""
    if len(text) < 200:
        return UNREADABLE  # scanned image, or a page that needs a browser
    flat = re.sub(r"\s+", " ", text)
    if not _TRACKED_RE.search(flat):
        return NOTHING
    cue = _AMENDS if kind == "act" else _UNDOES_IN_FULL if full_judgment else _UNDOES
    body = flat if kind == "ruling" else _QUOTED.sub(" ", flat)
    return CHANGES if any(cue.search(body[max(0, m.start() - _NEAR):m.end() + _NEAR]) for m in _TRACKED_RE.finditer(body)) else MENTIONS


def document_body(doc: Document) -> str:
    return doc.text or document_text(urlsplit(doc.url).path, fetch(doc.url))


def _look_at(doc: Document, readers: ProcessPoolExecutor) -> str:
    """Download and read one document."""
    began = time.monotonic()
    text = doc.text
    if not text:
        data = fetch(doc.url)
        text = readers.submit(read_text, urlsplit(doc.url).path, data, READ_LIMIT_S).result()
    effect = classify(text, doc.kind, full_judgment=not doc.text)
    if (took := time.monotonic() - began) > SLOW_S:
        log.warning("Slow: %.0f seconds for %s", took, doc.url)
    return effect


def _effect(job: Future[str], doc: Document) -> str:
    """A failure means "unreadable", which the next `find` tries again."""
    try:
        return job.result()
    except Exception as err:  # noqa: BLE001 - one bad document must not stop the others
        log.warning("Could not read %s: %s", doc.url, err)
        return UNREADABLE


def _list(page_url: str, since: int) -> list[Document]:
    try:
        return SOURCES[page_url](since)
    except Exception as err:  # noqa: BLE001 - a site being down must not hide the others
        log.warning("Could not open %s: %s", page_url, err)
        return []


def find(queue: Queue, since: int, on_progress: Callable[[int, int], None] | None = None) -> tuple[list[dict], list[str]]:
    """Look at every document not seen before. Returns the new entries, and the pages that could not be opened.

    Each result goes into `queue` at once, then `on_progress(done, total)` is called, so the caller can save as it goes. Sites are
    read side by side, each with at most DOWNLOADS_PER_SITE downloads at a time.
    """
    with ThreadPoolExecutor(max_workers=max(1, len(SOURCES))) as pool:
        lists = dict(zip(SOURCES, pool.map(lambda page_url: _list(page_url, since), SOURCES), strict=True))
    failed = [page_url for page_url, listed in lists.items() if not listed]  # an empty list usually means a new layout: say so
    docs = {d.url: d for listed in lists.values() for d in listed
            if queue.documents.get(d.url, {}).get("effect", UNREADABLE) == UNREADABLE}
    sites = {urlsplit(url).hostname: ThreadPoolExecutor(max_workers=DOWNLOADS_PER_SITE) for url in docs}
    readers = ProcessPoolExecutor(max_workers=min(MAX_READERS, os.cpu_count() or 1), mp_context=multiprocessing.get_context("spawn"),
                                  initializer=start_worker)
    try:
        jobs = {sites[urlsplit(url).hostname].submit(_look_at, d, readers): d for url, d in docs.items()}
        for done, job in enumerate(as_completed(jobs), start=1):
            d = jobs[job]
            queue.documents[d.url] = {"url": d.url, "kind": d.kind, "title": d.title, "day": d.day, "state": d.state,
                                      "effect": _effect(job, d), "read": False}
            if on_progress:
                on_progress(done, len(docs))
    finally:  # also on Ctrl+C: drop what has not started
        for pool in (*sites.values(), readers):
            pool.shutdown(wait=False, cancel_futures=True)
    return [queue.documents[url] for url in docs], failed


# ---------- read: Gemini drafts, code checks ----------

class DraftEvent(BaseModel):
    act: str
    section: str
    event_type: str
    event_date: str | None = None
    date_quote: str = ""
    quote: str = ""
    title: str = ""
    text_before: str = ""
    text_after: str = ""
    key_delta: str = ""
    penalty_change: str = ""
    successor_act: str = ""
    successor_section: str = ""
    change_category: str = ""
    jurisdiction: str = ALL_INDIA


class DraftBatch(BaseModel):
    events: list[DraftEvent] = Field(default_factory=list)


def excerpts(text: str, kind: str) -> str:
    """What Gemini reads of a long document. Act: the opening (title, start date) and the parts that name a tracked Act.
    Judgment: the opening, the parts that speak of undoing a law, and the end, where the court says what it orders."""
    flat = re.sub(r"\s+", " ", text)
    if len(flat) <= MAX_PROMPT_CHARS:
        return flat
    if kind == "ruling":
        ending = flat[-15_000:]
        return f"{_around(_UNDOES_IN_FULL, flat[:-15_000])[:MAX_PROMPT_CHARS - 15_100]} [...] {ending}"
    return _around(_TRACKED_RE, flat)[:MAX_PROMPT_CHARS]


def _around(cue: re.Pattern, flat: str) -> str:
    """The first 4,000 characters, then the text around each match."""
    spans = [(0, 4000)]
    for m in cue.finditer(flat):
        start, end = max(0, m.start() - 600), m.end() + 1500
        if start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return " [...] ".join(flat[a:b] for a, b in spans)


def issuer(doc: dict) -> str:
    """Who made this document: Parliament, a state, the Supreme Court or a High Court."""
    state = doc.get("state")  # entries queued before states were covered have none
    if doc["kind"] == "ruling":
        return HIGH_COURTS[state] if state else "Supreme Court of India"
    return f"State of {STATE_NAMES[state]}" if state else "Parliament"


def draft_events(doc: dict, text: str) -> list[DraftEvent]:
    """One Gemini call. It looks up what LexDiff already has with lookup_section and returns draft records."""
    from google.genai import types

    from .gemini_client import drafting_thinking, generate

    prompt = (f"Document type: {doc['kind']}\nMade by: {issuer(doc)}\nTitle: {doc['title']}\n"
              f"Decision date (rulings): {doc['day'] or 'not applicable'}\n"
              f"<document>\n{excerpts(text, doc['kind'])}\n</document>")
    config = types.GenerateContentConfig(
        system_instruction=UPDATE_SYSTEM, tools=[lookup_section], temperature=0, thinking_config=drafting_thinking(),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=20))
    answer = generate(settings.model_reason, prompt, config).text or ""
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Gemini returned no JSON")
    return DraftBatch.model_validate_json(answer[start:end + 1]).events


def _norm(text: str) -> str:
    text = text.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"}))
    return re.sub(r"\s+", "", text).lower()  # PDFs break words, so spacing is ignored


def _iso(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def problems(d: DraftEvent, doc: dict, text: str, index: LawIndex) -> list[str]:
    """Everything that stops this draft from being approved. An empty list means a person may approve it."""
    out = []
    source = _norm(text)
    act, section = normalize_act(d.act), normalize_section(d.section)
    if not is_official(doc["url"]):
        out.append("The source is not an official site.")
    if act not in {normalize_act(e.act) for e in index.events} | {normalize_act(e.successor_act) for e in index.events if e.successor_act}:
        out.append(f"{d.act} is not an Act LexDiff tracks.")
    if not re.fullmatch(r"\d+[A-Z]{0,2}(\(\w+\))*|Article \d+[A-Z]?", section):
        out.append(f"'{d.section}' is not a section number.")
    if d.event_type not in EVENT_TYPES:
        out.append(f"'{d.event_type}' is not an event type.")
    elif (d.event_type in COURT_EVENTS) != (doc["kind"] == "ruling"):
        out.append(f"'{d.event_type}' cannot come from {'a ruling' if doc['kind'] == 'ruling' else 'an Act'}.")
    if d.event_type == REPLACED and not (d.successor_act and d.successor_section and d.change_category in ("Renumbered", "Changed")):
        out.append("A replaced section needs its new section, and Renumbered or Changed.")
    if d.event_type == REPLACED and doc.get("state"):
        out.append("A State Act cannot replace a section for all of India.")
    if d.penalty_change not in ("", "lighter", "heavier"):
        out.append("The penalty change must be lighter, heavier or empty.")
    if d.jurisdiction != ALL_INDIA and d.jurisdiction not in STATE_NAMES:
        out.append(f"'{d.jurisdiction}' is not a state code.")
    if not (d.title and d.key_delta):
        out.append("The title or the summary of the change is missing.")
    quoted = _norm(d.quote)
    if len(quoted) < MIN_QUOTE_CHARS or quoted not in source:
        out.append("The quoted evidence is not in the document.")
    elif re.sub(r"\(.*|Article ", "", section).lower() not in quoted:
        out.append("The quoted evidence does not name this section.")
    if (did := _COURT_DID.get(d.event_type)) and not did.search(d.quote):
        out.append(f"The quoted evidence does not say the section was {d.event_type.lower()}.")
    out += _date_problems(d, doc, source)
    if _already_recorded(d, index):
        out.append("LexDiff already has this record.")
    return out


def _already_recorded(d: DraftEvent, index: LawIndex) -> bool:
    new = ((normalize_act(d.act), normalize_section(d.section)), d.event_type, _iso(d.event_date), d.jurisdiction)
    return any((e.key, e.event_type, e.event_date, e.jurisdiction) == new for e in index.events)


def _with_reach(d: DraftEvent, doc: dict) -> DraftEvent:
    """Where a record applies follows from who made the document, not from Gemini. A High Court's reach is on its judgment record."""
    if doc["kind"] == "ruling":
        return d.model_copy(update={"jurisdiction": ALL_INDIA})
    return d.model_copy(update={"jurisdiction": doc["state"]}) if doc.get("state") else d


def _date_problems(d: DraftEvent, doc: dict, source: str) -> list[str]:
    day = _iso(d.event_date)
    if day is None:
        return ["The start date is not in the document. Find the commencement notification, then approve with --date."]
    if doc["kind"] == "ruling":
        return [] if d.event_date == doc["day"] else ["The date is not the date of the ruling."]
    numbers = {int(n) for n in re.findall(r"\d+", d.date_quote)}
    month_named = f"{day:%B}".lower() in d.date_quote.lower() or bool(re.search(rf"[./-]0?{day.month}[./-]", d.date_quote))
    if _norm(d.date_quote) not in source or not {day.day, day.year} <= numbers or not month_named:
        return ["The start date is not proved by a quote. Check it, then approve with --date."]
    return []


def read(queue: Queue, doc: dict, text: str, index: LawIndex) -> list[dict]:
    """Draft, check and queue the records in one document."""
    added = []
    for d in (_with_reach(d, doc) for d in draft_events(doc, text)):
        key = "|".join((doc["url"], normalize_act(d.act), normalize_section(d.section), d.event_type))
        pid = hashlib.sha256(key.encode()).hexdigest()[:8]
        if queue.proposals.get(pid, {}).get("status") in ("approved", "rejected"):
            continue  # a person has already decided
        queue.proposals[pid] = {"status": "pending", "url": doc["url"], "event": d.model_dump(), "problems": problems(d, doc, text, index)}
        added.append({"id": pid, **queue.proposals[pid]})
    queue.documents[doc["url"]] = {**doc, "read": True}
    return added


# ---------- approve: a person decides ----------

def _record(pid: str, d: DraftEvent, doc: dict, index: LawIndex) -> dict[str, str]:
    """The CSV row. Fields the engine relies on are set here by rule, never by Gemini."""
    act = normalize_act(d.act)
    court = d.event_type in COURT_EVENTS
    law_type = next(e.law_type for e in index.events if act in (normalize_act(e.act), normalize_act(e.successor_act)))
    applies = {"substantive": "later_offences", "procedural": "later_proceedings", "evidence": "later_proceedings"}
    place = "" if d.jurisdiction == ALL_INDIA else d.jurisdiction
    slug = re.sub(r"[^a-z0-9]+", "-", f"{act} {d.section} {place} {d.event_type} {d.event_date}".lower()).strip("-")
    source = f"{doc['title']}, {issuer(doc)}, decided {doc['day']}" if court else doc["title"]
    row = {**d.model_dump(include={"event_type", "event_date", "title", "text_before", "text_after", "key_delta", "penalty_change",
                                   "successor_act", "successor_section", "change_category", "jurisdiction"}),
           "event_id": slug, "act": act, "section": normalize_section(d.section), "law_type": law_type,
           "applies_to": "from_beginning" if court else applies.get(law_type, "later_documents"), "contested": "false",
           "instrument": doc["title"], "judgment_id": _judgment_id(pid, doc) if court else "",
           "source_citation": source, "source_url": doc["url"], "verified": "false"}
    return {k: str(row.get(k) or "") for k in LawEvent.__dataclass_fields__}


def _judgment_id(pid: str, doc: dict) -> str:
    return f"{'hc' if doc.get('state') else 'sc'}_{pid}"


def _judgment(pid: str, d: DraftEvent, doc: dict) -> dict:
    state = doc.get("state")
    number = re.search(r"\b(?:Crl\.?\s?A|C\.?A|W\.?P|SLP|T\.?P|R\.?P)\.?[^,;]{0,20}?No\S*\s*\d+\S*", doc["title"])
    if state:  # High Court lists end the title with the case number
        number = re.search(r"[^,]*\d+/\d{4}$", doc["title"])
    return {"record_type": "section_history", "id": _judgment_id(pid, doc), "case_title": doc["title"],
            "case_number": number.group(0).strip() if number else None, "citation": None,
            "court": issuer(doc), "court_level": "HC" if state else "SC", "state": STATE_NAMES[state] if state else None, "bench": None,
            "decision_date": doc["day"], "holding_summary": d.key_delta, "source_url": doc["url"], "verified": False}


def approve(queue: Queue, pid: str, by: str, start_date: str | None = None, data_dir: Path = DATA_DIR) -> dict[str, str]:
    """Add one checked draft to the law data, unverified. `start_date` is a date the person found and takes responsibility for."""
    p = _pending(queue, pid)
    doc = queue.documents[p["url"]]
    d = DraftEvent(**p["event"])
    blockers = list(p["problems"])
    if start_date:
        if _iso(start_date) is None:
            raise ValueError("Write the date as YYYY-MM-DD")
        d = d.model_copy(update={"event_date": start_date})
        blockers = [b for b in blockers if not b.startswith("The start date")]
    index = load_csv(data_dir / "law_events.csv")
    if _already_recorded(d, index):
        blockers.append("LexDiff already has this record.")
    if blockers:
        raise ValueError(" ".join(dict.fromkeys(blockers)))
    row = _record(pid, d, doc, index)
    if row["event_id"] in {e.event_id for e in index.events}:
        raise ValueError(f"The record id {row['event_id']} is already used")
    event_from_dict(row)  # the same validation the app runs at startup
    if row["judgment_id"]:
        path = data_dir / "judgments.json"
        judgments = json.loads(path.read_text(encoding="utf-8"))
        judgments["judgments"].append(_judgment(pid, d, doc))
        _write(path, json.dumps(judgments, indent=2, ensure_ascii=False) + "\n")
    path = data_dir / "law_events.csv"
    line = io.StringIO()
    csv.DictWriter(line, list(row), lineterminator="\n").writerow(row)
    _write(path, path.read_text(encoding="utf-8").rstrip("\n") + "\n" + line.getvalue())
    p.update(status="approved", decided_by=by, decided_on=f"{datetime.now():%Y-%m-%d}", event=d.model_dump(), event_id=row["event_id"])
    return row


def reject(queue: Queue, pid: str, by: str, why: str) -> None:
    _pending(queue, pid).update(status="rejected", decided_by=by, decided_on=f"{datetime.now():%Y-%m-%d}", why=why)


def _pending(queue: Queue, pid: str) -> dict:
    p = queue.proposals.get(pid)
    if p is None:
        raise ValueError(f"No proposal {pid}")
    if p["status"] != "pending":
        raise ValueError(f"Proposal {pid} is already {p['status']}")
    return p
