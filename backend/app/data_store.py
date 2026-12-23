"""Versioned law data: loaded once from BigQuery, with the bundled CSV as fallback.

The data is a timeline. Each row is one dated event in the life of one section, from either of the two
ways a law changes: legislation (enacted, amended, replaced, repealed, ordinance, not in force) or
precedent (struck down, read down, stayed). Court events link to a record in judgments.json.
"""
from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR, settings

log = logging.getLogger(__name__)

# Canonical short codes for the Acts LexDiff knows about.
_ACT_ALIASES: dict[str, str] = {
    "ipc": "IPC", "indian penal code": "IPC", "indian penal code, 1860": "IPC",
    "bns": "BNS", "bharatiya nyaya sanhita": "BNS", "bharatiya nyaya sanhita, 2023": "BNS",
    "crpc": "CrPC", "cr.p.c": "CrPC", "cr.p.c.": "CrPC", "code of criminal procedure": "CrPC",
    "code of criminal procedure, 1973": "CrPC",
    "bnss": "BNSS", "bharatiya nagarik suraksha sanhita": "BNSS", "bharatiya nagarik suraksha sanhita, 2023": "BNSS",
    "iea": "IEA", "evidence act": "IEA", "indian evidence act": "IEA", "indian evidence act, 1872": "IEA",
    "bsa": "BSA", "bharatiya sakshya adhiniyam": "BSA", "bharatiya sakshya adhiniyam, 2023": "BSA",
    "it act": "IT Act", "it act, 2000": "IT Act", "information technology act": "IT Act", "information technology act, 2000": "IT Act",
    "constitution": "Constitution", "constitution of india": "Constitution",
    # Regulations / guidelines (matched as substrings of the cited name)
    "uniform span period guidelines": "UGC Span Guidelines 2015",
    "grievances of students) regulations, 2019": "UGC Grievance Regulations 2019",
    "grievances of students) regulations 2019": "UGC Grievance Regulations 2019",
    "grievances of students) regulations, 2023": "UGC Grievance Regulations 2023",
}

OLD_CRIMINAL_CODES = {"IPC", "CrPC", "IEA"}
NEW_CRIMINAL_CODES = {"BNS", "BNSS", "BSA"}
PENAL_ACTS = {"IPC", "BNS", "IT Act"}  # the offence date decides which law applies


def normalize_act(act: str) -> str:
    """Map an act name as written in a document to LexDiff's canonical code."""
    key = re.sub(r"\s+", " ", act.strip().lower()).rstrip(".")
    if key in _ACT_ALIASES:
        return _ACT_ALIASES[key]
    for alias, code in _ACT_ALIASES.items():
        if len(alias) > 4 and re.search(rf"\b{re.escape(alias)}", key):  # whole words: "credit act" is not "it act"
            return code
    return act.strip()


def normalize_section(section: str) -> str:
    """'Section 41-A' -> '41A', 'Art. 226' -> 'Article 226'."""
    s = section.strip()
    s = re.sub(r"^(section|sec\.?|s\.)\s*", "", s, flags=re.I)
    s = re.sub(r"^(article|art\.?)\s*", "Article ", s, flags=re.I)
    if re.match(r"^\d", s):  # statutory section numbers like 41-A, 303 (2)
        s = s.replace("-", "").replace(" ", "").upper()
    return s


ENACTED, AMENDED, REPLACED, REPEALED, ORDINANCE, NOT_IN_FORCE = (
    "Enacted", "Amended", "Replaced", "Repealed", "Ordinance", "Not in force")
STRUCK_DOWN, READ_DOWN, STAYED = "Struck down", "Read down", "Stayed"
COURT_EVENTS = (STRUCK_DOWN, STAYED, READ_DOWN)  # strongest effect first
EVENT_TYPES = (ENACTED, AMENDED, REPLACED, REPEALED, ORDINANCE, NOT_IN_FORCE, *COURT_EVENTS)
ALL_INDIA = "IN"
FROM_JUDGMENT = "from_judgment"  # applies_to: the court limited its ruling to later facts (default: from the beginning)

STATE_CODES = {
    "andhra pradesh": "AP", "arunachal pradesh": "AR", "assam": "AS", "bihar": "BR", "chhattisgarh": "CG", "delhi": "DL",
    "goa": "GA", "gujarat": "GJ", "haryana": "HR", "himachal pradesh": "HP", "jammu and kashmir": "JK", "jharkhand": "JH",
    "karnataka": "KA", "kerala": "KL", "ladakh": "LA", "madhya pradesh": "MP", "maharashtra": "MH", "manipur": "MN",
    "meghalaya": "ML", "mizoram": "MZ", "nagaland": "NL", "odisha": "OD", "puducherry": "PY", "punjab": "PB",
    "rajasthan": "RJ", "sikkim": "SK", "tamil nadu": "TN", "telangana": "TS", "tripura": "TR", "uttar pradesh": "UP",
    "uttarakhand": "UK", "west bengal": "WB",
}
# The High Court of each state and union territory. Some serve several, and bind all of them.
HIGH_COURTS = {
    "AP": "Andhra Pradesh High Court", "AR": "Gauhati High Court", "AS": "Gauhati High Court", "BR": "Patna High Court",
    "CG": "Chhattisgarh High Court", "DL": "Delhi High Court", "GA": "Bombay High Court", "GJ": "Gujarat High Court",
    "HR": "Punjab & Haryana High Court", "HP": "Himachal Pradesh High Court", "JK": "High Court of Jammu & Kashmir and Ladakh",
    "JH": "Jharkhand High Court", "KA": "Karnataka High Court", "KL": "Kerala High Court",
    "LA": "High Court of Jammu & Kashmir and Ladakh", "MP": "Madhya Pradesh High Court", "MH": "Bombay High Court",
    "MN": "Manipur High Court", "ML": "Meghalaya High Court", "MZ": "Gauhati High Court", "NL": "Gauhati High Court",
    "OD": "Orissa High Court", "PY": "Madras High Court", "PB": "Punjab & Haryana High Court", "RJ": "Rajasthan High Court",
    "SK": "Sikkim High Court", "TN": "Madras High Court", "TS": "Telangana High Court", "TR": "Tripura High Court",
    "UP": "Allahabad High Court", "UK": "Uttarakhand High Court", "WB": "Calcutta High Court",
}
STATE_NAMES = {code: name.title().replace(" And ", " and ") for name, code in STATE_CODES.items()}


def state_code(state: str | None) -> str | None:
    """'Uttar Pradesh' -> 'UP'; None if the state is missing or not recognised."""
    text = (state or "").strip()
    return text.upper() if text.upper() in STATE_NAMES else STATE_CODES.get(text.lower())


@dataclass(frozen=True)
class LawEvent:
    """One dated event in the life of one section."""
    event_id: str
    act: str
    section: str
    event_type: str
    event_date: date            # legislation: when it took effect; court: when it was decided
    end_date: date | None       # when it lapsed or was undone (ordinances, stays, reversed rulings)
    jurisdiction: str           # IN, or a state code for a state amendment
    law_type: str
    applies_to: str
    successor_act: str
    successor_section: str
    change_category: str        # for Replaced: Renumbered | Changed
    penalty_change: str         # lighter | heavier | ""
    contested: bool             # courts have not settled this event: always Needs review
    title: str
    text_before: str
    text_after: str
    key_delta: str
    instrument: str             # the Act, notification or judgment behind the event
    judgment_id: str
    source_citation: str
    source_url: str
    verified: bool
    verified_by: str
    verified_on: str

    @property
    def key(self) -> tuple[str, str]:
        return normalize_act(self.act), normalize_section(self.section)

    @property
    def successor_key(self) -> tuple[str, str] | None:
        return (normalize_act(self.successor_act), normalize_section(self.successor_section)) if self.successor_act else None

    @property
    def national(self) -> bool:
        return self.jurisdiction == ALL_INDIA

    @property
    def is_court(self) -> bool:
        return self.event_type in COURT_EVENTS

    @property
    def sources(self) -> list[str]:
        return [x for x in (self.source_citation, self.source_url) if x]

    def active_on(self, day: date) -> bool:
        return self.event_date <= day and (self.end_date is None or day < self.end_date)


@dataclass
class LawIndex:
    events: list[LawEvent] = field(default_factory=list)
    source: str = "csv"
    signed_judgments: frozenset[str] = frozenset()  # judgments behind events a lawyer has signed off

    def events_for(self, act: str, section: str) -> list[LawEvent]:
        """Every event recorded against exactly this section, oldest first."""
        key = (normalize_act(act), normalize_section(section))
        return sorted((e for e in self.events if e.key == key), key=lambda e: e.event_date)

    def transition(self, act: str, section: str) -> LawEvent | None:
        """The all-India event that ended this section: replaced by another provision, or repealed."""
        ends = (REPLACED, REPEALED)
        if found := [e for e in self.events_for(act, section) if e.national and e.event_type in ends]:
            return found[-1]
        # Regulations are often cited as a whole instrument: match on the instrument alone.
        code = normalize_act(act)
        same_act = [e for e in self.events if e.key[0] == code and e.law_type == "regulation" and e.event_type in ends]
        return same_act[0] if len(same_act) == 1 else None

    def predecessor(self, act: str, section: str) -> LawEvent | None:
        """The event through which this section replaced an older one."""
        key = (normalize_act(act), normalize_section(section))
        return next((e for e in self.events if e.successor_key == key), None)

    def subsections_of(self, act: str, section: str) -> list[LawEvent]:
        """Recorded sub-sections when a whole section is cited: 'BNS 318' -> the events behind 318(2) and 318(4)."""
        code, sec = normalize_act(act), normalize_section(section)
        return [e for e in self.events if e.successor_key and e.successor_key[0] == code and e.successor_key[1].startswith(sec + "(")]

    def enacted(self, act: str, section: str) -> LawEvent | None:
        return next((e for e in self.events_for(act, section) if e.national and e.event_type == ENACTED), None)

    def find(self, act: str, section: str) -> LawEvent | None:
        """The event that best explains a section: how it ended, where it came from, or its own first event."""
        own = [e for e in self.events_for(act, section) if e.national]
        return self.transition(act, section) or self.predecessor(act, section) or (own[0] if own else None)

    def timeline(self, act: str, section: str, state: str | None = None) -> list[LawEvent]:
        """The section's whole history with its older or newer counterpart. With a state: all-India plus that state's events."""
        keys = {(normalize_act(act), normalize_section(section))}
        main = self.find(act, section)
        if main is not None:
            keys |= {main.key} | ({main.successor_key} if main.successor_key else set())
        code = state_code(state)
        found = [e for e in self.events if e.key in keys and (e.national or code is None or e.jurisdiction == code)]
        return sorted(found, key=lambda e: (e.event_date, e.jurisdiction))

    def known_provisions(self) -> set[tuple[str, str]]:
        """Sections a redline may cite. Struck-down sections and ones not in force are never safe to cite."""
        out = {k for e in self.events for k in (e.key, e.successor_key) if k}
        return out - {e.key for e in self.events if e.event_type in (STRUCK_DOWN, NOT_IN_FORCE) and e.national and e.end_date is None}


def _as_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    return date.fromisoformat(text) if text else None


def event_from_dict(d: dict) -> LawEvent:
    row = {k: str(d.get(k) or "").strip() for k in LawEvent.__dataclass_fields__}
    if row["event_type"] not in EVENT_TYPES:
        raise ValueError(f"Unknown event_type {row['event_type']!r} in law event {row['event_id']!r}")
    return LawEvent(**{**row, "event_date": _as_date(d["event_date"]), "end_date": _as_date(d.get("end_date")),
                       "jurisdiction": row["jurisdiction"] or ALL_INDIA,
                       "contested": row["contested"].lower() == "true", "verified": row["verified"].lower() == "true"})


def load_csv(path: Path = DATA_DIR / "law_events.csv") -> LawIndex:
    with path.open(newline="", encoding="utf-8") as f:
        events = [event_from_dict(d) for d in csv.DictReader(f)]
    log.info("Loaded %d law events from %s", len(events), path)
    return LawIndex(events=events, source="csv")


def load_bigquery(table: str) -> LawIndex:
    from google.cloud import bigquery  # imported lazily so tests run without GCP libs

    client = bigquery.Client(project=table.split(".")[0])  # project from "project.dataset.table"
    events = [event_from_dict(dict(r)) for r in client.query(f"SELECT * FROM `{table}`").result(timeout=30)]
    log.info("Loaded %d law events from BigQuery table %s", len(events), table)
    return LawIndex(events=events, source="bigquery")


@lru_cache(maxsize=1)
def base_index() -> LawIndex:
    """The law data as published. Loaded once per process: BigQuery if configured, otherwise (or on failure) the CSV."""
    if settings.bq_table:
        try:
            return load_bigquery(settings.bq_table)
        except Exception:  # noqa: BLE001 - demo must survive a BigQuery outage
            log.exception("BigQuery load failed; falling back to bundled CSV")
    return load_csv()


@lru_cache(maxsize=1)
def get_index() -> LawIndex:
    """The law data with lawyers' sign-offs applied. If sign-offs cannot be read, records count as not signed off."""
    from . import signoffs, store

    try:
        return signoffs.with_signoffs(base_index())
    except store.StoreError:
        log.error("Sign-offs are unavailable; every record without one in the data file counts as unverified")
        return base_index()


def refresh_signoffs() -> None:
    """After a lawyer's decision: the next request sees it."""
    get_index.cache_clear()
    get_treatments.cache_clear()


# ---------- Higher-court judgment records (Precedent Impact) ----------

JUDGMENTS_FILE = DATA_DIR / "judgments.json"


@lru_cache(maxsize=1)
def load_judgments(path: Path = JUDGMENTS_FILE) -> dict:
    """Verified higher-court judgment records; an empty set if the file is missing or unreadable."""
    import json

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        log.info("Loaded %d judgment records from %s", len(data.get("judgments", [])), path)
        return data
    except (OSError, ValueError):
        log.exception("Could not load judgment records from %s; Precedent Impact disabled", path)
        return {"judgments": []}


def precedent_records() -> list[dict]:
    """Judgments that Precedent Impact matches and may cite. Rulings recorded only for a section's timeline are left out,
    so the brief's citation check stays strict."""
    return [j for j in load_judgments()["judgments"] if j.get("record_type") != "section_history"]


def base_judgment(judgment_id: str) -> dict | None:
    return next((j for j in load_judgments()["judgments"] if j["id"] == judgment_id), None)


def find_judgment(judgment_id: str) -> dict | None:
    """A judgment record; it counts as verified once a lawyer has signed off the event it stands behind."""
    j = base_judgment(judgment_id)
    return j | {"verified": True} if j and judgment_id in get_index().signed_judgments else j


@lru_cache(maxsize=1)
def base_treatments(path: Path = DATA_DIR / "treatments.json") -> list[dict]:
    """What later courts did to earlier judgments (overruled, stayed, ...)."""
    import json

    try:
        return json.loads(path.read_text(encoding="utf-8"))["treatments"]
    except (OSError, ValueError, KeyError):
        log.exception("Could not load %s; the good-law check is off", path)
        return []


@lru_cache(maxsize=1)
def get_treatments() -> list[dict]:
    """Judgment treatments with lawyers' sign-offs applied."""
    from . import signoffs, store

    try:
        return signoffs.signed_treatments()
    except store.StoreError:
        return base_treatments()
