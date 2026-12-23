"""The wider test set (eval/scenarios.py, eval/rulings.json) without Gemini: LexDiff may be cautious, never wrong."""
from datetime import date

import pytest

from app.extract import extract_with_regex
from eval.run_cases import run


@pytest.fixture(scope="module")
def report() -> dict:
    return run()


@pytest.mark.parametrize("group", ["documents", "held_out", "rulings"])
def test_no_firm_answer_is_wrong(report, group):
    assert report[group]["wrong"] == 0, report["problems"]


def test_set_is_large_enough_and_known_styles_are_read(report):
    assert report["documents"]["items"] + report["held_out"]["items"] >= 50
    assert report["documents"]["facts_correct"] == report["documents"]["facts"]


@pytest.mark.parametrize("text, wanted", [
    ("Offence u/s 420/406 r/w 34 I.P.C. at Kochi, Kerala", {("420", "I.P.C."), ("406", "I.P.C."), ("34", "I.P.C.")}),
    ("Section 438 or Section 439 of the Code of Criminal Procedure, 1973",
     {("438", "Code of Criminal Procedure, 1973"), ("439", "Code of Criminal Procedure, 1973")}),
    ("Sections 303(2) and 351(2) of the BNS", {("303(2)", "BNS"), ("351(2)", "BNS")}),
])
def test_fallback_reads_common_citation_styles(text, wanted):
    assert {(c.section, c.act) for c in extract_with_regex(text).citations} == wanted


@pytest.mark.parametrize("written", ["18.08.2024", "18/08/2024", "18-08-2024", "18th August, 2024", "18 August 2024"])
def test_fallback_reads_common_date_styles_day_first(written):
    case = extract_with_regex(f"The offence took place on {written}. FIR dated {written}.")
    assert case.offence_date == case.fir_date == date(2024, 8, 18)


def test_impossible_numeric_date_is_ignored():
    assert extract_with_regex("Incident dated 08.18.2024.").offence_date is None
