"""Versioned law data: loaded once from BigQuery, with the bundled CSV as fallback.

Each row links an old provision to its replacement (or to nothing, if repealed),
with the date the change took effect and the jurisdiction it applies to.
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
    "constitution": "Constitution", "constitution of india": "Constitution",
    # Regulations / guidelines (matched as substrings of the cited name)
    "uniform span period guidelines": "UGC Span Guidelines 2015",
    "grievances of students) regulations, 2019": "UGC Grievance Regulations 2019",
    "grievances of students) regulations 2019": "UGC Grievance Regulations 2019",
    "grievances of students) regulations, 2023": "UGC Grievance Regulations 2023",
}

OLD_CRIMINAL_CODES = {"IPC", "CrPC", "IEA"}
NEW_CRIMINAL_CODES = {"BNS", "BNSS", "BSA"}


def normalize_act(act: str) -> str:
    """Map an act name as written in a document to LexDiff's canonical code."""
    key = re.sub(r"\s+", " ", act.strip().lower()).rstrip(".")
    if key in _ACT_ALIASES:
        return _ACT_ALIASES[key]
    for alias, code in _ACT_ALIASES.items():
        if len(alias) > 4 and alias in key:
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


@dataclass(frozen=True)
class LawRow:
    old_act: str
    old_section: str
    new_act: str
    new_section: str
    law_type: str
    jurisdiction: str
    effective_from: date
    effective_to: date | None
    change_category: str
    offence_title: str
    old_summary: str
    new_summary: str
    key_delta: str
    source_citation: str
    source_url: str
    verified: bool


@dataclass
class LawIndex:
    rows: list[LawRow] = field(default_factory=list)
    source: str = "csv"

    def by_old(self, act: str, section: str) -> LawRow | None:
        a, s = normalize_act(act), normalize_section(section)
        for r in self.rows:
            if normalize_act(r.old_act) == a and normalize_section(r.old_section) == s:
                return r
        # Regulations are often cited as a whole instrument: match on the instrument alone.
        same_act = [r for r in self.rows if normalize_act(r.old_act) == a and r.law_type == "regulation"]
        return same_act[0] if len(same_act) == 1 else None

    def by_new(self, act: str, section: str) -> LawRow | None:
        a, s = normalize_act(act), normalize_section(section)
        for r in self.rows:
            if r.new_act and normalize_act(r.new_act) == a and normalize_section(r.new_section) == s:
                return r
        return None

    def find(self, act: str, section: str) -> LawRow | None:
        return self.by_old(act, section) or self.by_new(act, section)

    def known_provisions(self) -> set[tuple[str, str]]:
        out: set[tuple[str, str]] = set()
        for r in self.rows:
            out.add((normalize_act(r.old_act), normalize_section(r.old_section)))
            if r.new_act:
                out.add((normalize_act(r.new_act), normalize_section(r.new_section)))
        return out


def _parse_date(value: str | None) -> date | None:
    value = (value or "").strip()
    return date.fromisoformat(value) if value else None


def _row_from_dict(d: dict) -> LawRow:
    return LawRow(
        old_act=str(d["old_act"]).strip(),
        old_section=str(d["old_section"]).strip(),
        new_act=str(d.get("new_act") or "").strip(),
        new_section=str(d.get("new_section") or "").strip(),
        law_type=str(d["law_type"]).strip(),
        jurisdiction=str(d.get("jurisdiction") or "IN").strip(),
        effective_from=d["effective_from"] if isinstance(d["effective_from"], date) else _parse_date(d["effective_from"]),
        effective_to=d.get("effective_to") if isinstance(d.get("effective_to"), date) else _parse_date(d.get("effective_to")),
        change_category=str(d["change_category"]).strip(),
        offence_title=str(d.get("offence_title") or ""),
        old_summary=str(d.get("old_summary") or ""),
        new_summary=str(d.get("new_summary") or ""),
        key_delta=str(d.get("key_delta") or ""),
        source_citation=str(d.get("source_citation") or ""),
        source_url=str(d.get("source_url") or ""),
        verified=str(d.get("verified", "false")).lower() == "true",
    )


def load_csv(path: Path = DATA_DIR / "laws.csv") -> LawIndex:
    with path.open(newline="", encoding="utf-8") as f:
        rows = [_row_from_dict(d) for d in csv.DictReader(f)]
    log.info("Loaded %d law rows from %s", len(rows), path)
    return LawIndex(rows=rows, source="csv")


def load_bigquery(table: str) -> LawIndex:
    from google.cloud import bigquery  # imported lazily so tests run without GCP libs

    client = bigquery.Client(project=table.split(".")[0])  # project from "project.dataset.table"
    rows = [_row_from_dict(dict(r)) for r in client.query(f"SELECT * FROM `{table}`").result(timeout=30)]
    log.info("Loaded %d law rows from BigQuery table %s", len(rows), table)
    return LawIndex(rows=rows, source="bigquery")


@lru_cache(maxsize=1)
def get_index() -> LawIndex:
    """Load once per process: BigQuery if configured, otherwise (or on failure) the CSV."""
    if settings.bq_table:
        try:
            return load_bigquery(settings.bq_table)
        except Exception:  # noqa: BLE001 - demo must survive a BigQuery outage
            log.exception("BigQuery load failed; falling back to bundled CSV")
    return load_csv()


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


def find_judgment(judgment_id: str) -> dict | None:
    return next((j for j in load_judgments()["judgments"] if j["id"] == judgment_id), None)
