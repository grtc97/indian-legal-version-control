"""Tests for the Applicability Engine: one test per legal scenario in the demo."""
from datetime import date

import pytest

from app.applicability import assess_citation
from app.data_store import load_csv
from app.models import ExtractedCase, Status


@pytest.fixture(scope="module")
def index():
    return load_csv()


def case(**kw) -> ExtractedCase:
    return ExtractedCase(state=kw.pop("state", "Maharashtra"), **kw)


# --- case1: offence Oct 2023, FIR Nov 2023, anticipatory bail filed 14 Aug 2024 ---
CASE1 = dict(offence_date=date(2023, 10, 10), fir_date=date(2023, 11, 14), filing_date=date(2024, 8, 14))
# --- case1b: same facts, FIR registered 20 Aug 2024 ---
CASE1B = dict(offence_date=date(2023, 10, 10), fir_date=date(2024, 8, 20), filing_date=date(2024, 9, 5))
# --- case2: offence 18 Aug 2024, FIR 20 Aug 2024, quashing petition 10 Oct 2024 ---
CASE2 = dict(offence_date=date(2024, 8, 18), fir_date=date(2024, 8, 20), filing_date=date(2024, 10, 10))


@pytest.mark.parametrize("section", ["420", "406", "120B"])
def test_pre_july_offence_keeps_ipc(index, section):
    a = assess_citation("Indian Penal Code, 1860", section, case(**CASE1), index)
    assert a.status == Status.OLD_LAW_APPLIES
    assert "before 1 July 2024" in a.reason


def test_ipc_kept_even_when_fir_is_after_july(index):
    a = assess_citation("IPC", "420", case(**CASE1B), index)
    assert a.status == Status.OLD_LAW_APPLIES


def test_procedural_needs_review_when_fir_pending_before_july(index):
    a = assess_citation("Code of Criminal Procedure, 1973", "438", case(**CASE1), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "Bombay High Court" in (a.binding_note or "")


def test_one_date_changes_the_answer(index):
    """Demo moment: case1 vs case1b differ only in the FIR date."""
    before = assess_citation("CrPC", "438", case(**CASE1), index)
    after = assess_citation("CrPC", "438", case(**CASE1B), index)
    assert before.status == Status.NEEDS_REVIEW
    assert after.status == Status.RENUMBERED
    assert (after.new_act, after.new_section) == ("BNSS", "482")


def test_41a_moves_to_bnss_35_3(index):
    a = assess_citation("CrPC", "41A", case(**CASE1B), index)
    assert (a.new_act, a.new_section) == ("BNSS", "35(3)")


def test_post_july_offence_must_change(index):
    a = assess_citation("IPC", "379", case(**CASE2), index)
    assert a.status == Status.CHANGED
    assert a.new_section == "303(2)"
    assert "community-service" in a.key_delta.lower()


def test_ipc_377_has_no_equivalent(index):
    a = assess_citation("IPC", "377", case(**CASE2), index)
    assert a.status == Status.REPEALED
    assert a.new_section is None


def test_quashing_petition_under_bnss_528(index):
    a = assess_citation("CrPC", "482", case(**CASE2), index)
    assert (a.new_act, a.new_section) == ("BNSS", "528")


def test_filing_before_july_keeps_crpc(index):
    a = assess_citation("CrPC", "439", case(offence_date=date(2023, 5, 1), fir_date=date(2023, 5, 2),
                                             filing_date=date(2024, 3, 1)), index)
    assert a.status == Status.OLD_LAW_APPLIES


def test_missing_offence_date_needs_review(index):
    a = assess_citation("IPC", "420", case(filing_date=date(2025, 1, 1)), index)
    assert a.status == Status.NEEDS_REVIEW


def test_unknown_provision_needs_review(index):
    a = assess_citation("IPC", "999", case(**CASE2), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "not in LexDiff" in a.reason


def test_bns_cited_for_pre_july_offence_is_flagged(index):
    a = assess_citation("BNS", "318(4)", case(**CASE1), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "IPC" in a.reason


def test_superseded_regulation(index):
    writ = case(offence_date=date(2024, 9, 12), filing_date=date(2024, 11, 8))
    a = assess_citation("UGC Grievance Regulations 2019", "Regulations", writ, index)
    assert a.status == Status.CHANGED
    assert a.new_act == "UGC Grievance Regulations 2023"


def test_constitution_article_is_valid(index):
    a = assess_citation("Constitution of India", "Article 226", case(filing_date=date(2024, 11, 8)), index)
    assert a.status == Status.VALID


# --- missing dates never produce a silent change (regression tests from the review) ---

def test_bns_cited_without_offence_date_needs_review(index):
    a = assess_citation("BNS", "318(4)", case(filing_date=date(2024, 9, 1)), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "offence date" in a.reason


def test_procedural_without_fir_or_offence_date_needs_review(index):
    a = assess_citation("CrPC", "438", case(filing_date=date(2024, 9, 1)), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "offence date is also missing" in a.reason


def test_unmapped_new_code_section_before_july_needs_review(index):
    a = assess_citation("BNSS", "999", case(**CASE1), index)
    assert a.status == Status.NEEDS_REVIEW


# --- offences that run across 1 July 2024 are never decided on the first date alone ---

@pytest.mark.parametrize("section", ["420", "377"])
@pytest.mark.parametrize("end", [date(2024, 7, 1), date(2024, 8, 20)])
def test_offence_across_the_transition_needs_review(index, section, end):
    a = assess_citation("IPC", section, case(offence_date=date(2024, 5, 3), offence_end_date=end), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "2024-05-03" in a.reason and end.isoformat() in a.reason


def test_bns_cited_for_offence_across_the_transition_needs_review(index):
    a = assess_citation("BNS", "318(4)", case(offence_date=date(2024, 5, 3), offence_end_date=date(2024, 8, 20)), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "2024-08-20" in a.reason


def test_offence_dates_in_the_wrong_order_still_need_review(index):
    a = assess_citation("IPC", "420", case(offence_date=date(2024, 8, 20), offence_end_date=date(2024, 5, 3)), index)
    assert a.status == Status.NEEDS_REVIEW


@pytest.mark.parametrize("start, end, status", [
    (date(2024, 5, 3), date(2024, 6, 30), Status.OLD_LAW_APPLIES),  # wholly before
    (date(2024, 7, 1), date(2024, 8, 20), Status.RENUMBERED),       # wholly on or after
])
def test_offence_range_on_one_side_is_decided(index, start, end, status):
    assert assess_citation("IPC", "420", case(offence_date=start, offence_end_date=end), index).status == status


# --- being in a code that is in force does not make a section real: unknown sections are never "Valid" ---

@pytest.mark.parametrize("act, section", [("BNS", "999"), ("BNSS", "999"), ("BSA", "999")])
def test_unknown_new_code_section_needs_review(index, act, section):
    a = assess_citation(act, section, case(**CASE2), index)
    assert a.status == Status.NEEDS_REVIEW
    assert "not in LexDiff" in a.reason


@pytest.mark.parametrize("act, section", [("BNS", "303(2)"), ("BNSS", "528"), ("BSA", "63")])
def test_known_new_code_section_stays_valid(index, act, section):
    assert assess_citation(act, section, case(**CASE2), index).status == Status.VALID
