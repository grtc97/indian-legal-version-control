"""Several incidents in one document: each charge is judged on the date of its own incident, but only where the document says so."""
from datetime import date

import pytest

from app import extract
from app.applicability import assess_case
from app.data_store import get_index
from app.extract import confirm_charge_dates, extract_with_regex
from app.models import ExtractedCase, ExtractedCitation, Status
from app.watch import _case

MAY, AUGUST = date(2024, 5, 3), date(2024, 8, 20)
FIRST = "The first offence, under Section 420 of the IPC, was committed on 3 May 2024. "
SECOND = "The second offence, under Section 506 of the IPC, took place on 20 August 2024. "
OLD, NEW, REVIEW = Status.OLD_LAW_APPLIES, Status.RENUMBERED, Status.NEEDS_REVIEW


def statuses(case: ExtractedCase) -> dict[str, Status]:
    return {a.section: a.status for a in assess_case(case, get_index())}


@pytest.mark.parametrize("text", [
    FIRST + SECOND,
    FIRST + SECOND + "The FIR was registered on 25 August 2024. Section 420 of the IPC is also argued below. Filed on 10 October 2024.",
    "The offence under Section 420 of the IPC was committed on 3 May 2024 and the offence under Section 506 of the IPC on 20 August 2024.",
    "On 3 May 2024 the accused committed an offence under Section 420 of the IPC and on 20 August 2024 under Section 506 of the IPC.",
])
def test_each_charge_gets_its_own_date(text):
    assert statuses(extract_with_regex(text)) == {"420": OLD, "506": NEW}


@pytest.mark.parametrize("text, expected", [
    ("The offences under Sections 420 and 506 of the IPC were committed on 3 May 2024 and 20 August 2024.", {"420": REVIEW, "506": REVIEW}),
    ("The offences under Sections 420 and 506 of the IPC were committed on 3 May 2024 and 20 August 2024 respectively.",
     {"420": REVIEW, "506": REVIEW}),
    (FIRST + "A second incident occurred on 20 August 2024.", {"420": REVIEW}),              # an incident without its own section
    (FIRST + SECOND + "A third incident took place on 1 September 2024.", {"420": REVIEW, "506": REVIEW}),
    (FIRST + SECOND.replace("506", "420"), {"420": REVIEW}),                                   # one section, both incidents
    ("The offence under Section 420 of the IPC took place from 3 May 2024 till 20 August 2024. " + SECOND, {"420": REVIEW, "506": NEW}),
    ("The offence under Section 498A of the IPC has continued from 3 May 2024 till date. " + SECOND + "Date: 10 October 2024",
     {"498A": REVIEW, "506": REVIEW}),
])
def test_anything_unclear_stays_with_the_lawyer(text, expected):
    assert statuses(extract_with_regex(text)) == expected


def test_the_answer_says_which_incident_it_used():
    first, second = assess_case(extract_with_regex(FIRST + SECOND), get_index())
    assert "ties this charge to the incident of 3 May 2024; confirm" in first.reason and first.offence_date == MAY
    assert second.offence_date == AUGUST and second.confidence <= 0.85


def test_a_section_with_no_incident_of_its_own_is_not_settled():
    text = FIRST + SECOND + "The accused is also charged under Section 406 of the IPC."
    assert statuses(extract_with_regex(text)) == {"420": OLD, "506": NEW, "406": REVIEW}


def test_procedure_still_depends_on_the_case_dates():
    text = FIRST + SECOND + "The applicant seeks bail under Section 439 of the CrPC."
    case = extract_with_regex(text)
    assert next(c for c in case.citations if c.section == "439").offence_date is None


def gemini_case(**dates) -> ExtractedCase:
    """What Gemini might return: section -> (first, last)."""
    return ExtractedCase(offence_date=MAY, offence_end_date=AUGUST, citations=[
        ExtractedCitation(act="IPC", section=s.strip("_"), context="", offence_date=d[0], offence_end_date=d[1]) for s, d in dates.items()])


def test_gemini_dates_are_kept_only_when_the_text_agrees():
    right = confirm_charge_dates(gemini_case(_420=(MAY, None), _506=(AUGUST, None)), FIRST + SECOND)
    assert statuses(right) == {"420": OLD, "506": NEW}
    swapped = confirm_charge_dates(gemini_case(_420=(AUGUST, None), _506=(MAY, None)), FIRST + SECOND)
    assert all(c.offence_date is None for c in swapped.citations) and statuses(swapped) == {"420": REVIEW, "506": REVIEW}


def test_gemini_can_tie_a_date_from_the_next_sentence():
    text = ("On 3 May 2024 the incident at the shop took place. The accused is charged for it under Section 420 of the IPC. "
            "A second incident occurred on 20 August 2024. That is charged under Section 506 of the IPC.")
    assert statuses(extract_with_regex(text)) == {"420": REVIEW, "506": REVIEW}  # the code alone does not read across sentences
    read = confirm_charge_dates(gemini_case(_420=(MAY, None), _506=(AUGUST, None)), text)
    assert statuses(read) == {"420": OLD, "506": NEW}
    invented = confirm_charge_dates(gemini_case(_420=(date(2024, 5, 9), None), _506=(AUGUST, None)), text)
    assert all(c.offence_date is None for c in invented.citations)


def test_the_check_runs_on_every_gemini_reading(monkeypatch):
    monkeypatch.setattr(extract, "extract_with_gemini", lambda *a, **k: gemini_case(_420=(AUGUST, None), _506=(MAY, None)))
    text = (FIRST + SECOND).encode()
    case = extract.extract("a.txt", text, [])
    assert statuses(case) == {"420": REVIEW, "506": REVIEW}  # swapped by Gemini: dropped, never repeated


def test_a_watched_case_keeps_the_dates_of_its_charges():
    sections = [{"act": "IPC", "section": "420", "offence_date": "2024-05-03"},
                {"act": "IPC", "section": "506", "offence_date": "2024-08-20"}]
    case = _case({"state": None, "sections": sections, "offence_date": "2024-05-03", "offence_end_date": "2024-08-20", "fir_date": None,
                  "filing_date": None})
    assert statuses(case) == {"420": OLD, "506": NEW}
