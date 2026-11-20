"""End-to-end over the real sample documents, using the no-Gemini fallback path.

Guarantees the demo gives correct answers even if Gemini is unavailable.
"""
import logging
from pathlib import Path

import pytest

from app.applicability import assess_case
from app.data_store import load_csv
from app.extract import document_text, extract_with_regex
from app.models import Status

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
INDEX = load_csv()
logging.disable(logging.WARNING)


def statuses(name: str) -> dict[str, Status]:
    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"{name} not present")
    case = extract_with_regex(document_text(path.name, path.read_bytes()))
    return {f"{a.act} {a.section}": a.status for a in assess_case(case, INDEX)}


def test_case1_ipc_kept_procedure_needs_review():
    s = statuses("case1_bail_2023_offence_fir_pre_july.docx")
    assert s["IPC 420"] == Status.OLD_LAW_APPLIES
    assert s["CrPC 438"] == Status.NEEDS_REVIEW


def test_case1b_one_date_changes_procedure():
    s = statuses("case1b_bail_2023_offence_fir_post_july.docx")
    assert s["IPC 420"] == Status.OLD_LAW_APPLIES
    assert s["CrPC 438"] == Status.RENUMBERED
    assert s["CrPC 41A"] == Status.RENUMBERED


def test_case2_everything_moves_and_377_is_repealed():
    s = statuses("case2_quashing_post_july_2024.docx")
    assert s["CrPC 482"] == Status.RENUMBERED
    assert s["IPC 379"] == Status.CHANGED
    assert s["IPC 377"] == Status.REPEALED


def test_writ_regulations_superseded():
    s = statuses("writ1_university_reentry.docx")
    assert s["Constitution Article 226"] == Status.VALID
    assert s["UGC Grievance Regulations 2019 Regulations"] == Status.CHANGED
