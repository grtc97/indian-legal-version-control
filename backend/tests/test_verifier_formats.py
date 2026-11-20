"""Verifier: reference parsing across real citation styles, and engine-consistency checks.

Regression tests for two bugs found in review: "BNSS" was read as "BNS", and
plural or short-form references ("Sections 303(2) and 999 of the BNS", "BNS 999")
were never checked, so an invented section could pass as verified.
"""
from datetime import date

import pytest

from app.applicability import assess_citation
from app.data_store import load_csv
from app.models import ExtractedCase, Redline
from app.redline import parse_redlines
from app.verify import referenced_provisions, verify_all, verify_redline

INDEX = load_csv()
CASE2 = ExtractedCase(state="Maharashtra", offence_date=date(2024, 8, 18), fir_date=date(2024, 8, 20),
                      filing_date=date(2024, 10, 10))


@pytest.mark.parametrize("text, expected", [
    ("Section 528 of the BNSS", [("BNSS", "528")]),
    ("Section 528 of the Bharatiya Nagarik Suraksha Sanhita, 2023", [("BNSS", "528")]),
    ("Sections 303(2) and 351(2) of the Bharatiya Nyaya Sanhita, 2023", [("BNS", "303(2)"), ("BNS", "351(2)")]),
    ("ss. 303(2), 351(2) BNS", [("BNS", "303(2)"), ("BNS", "351(2)")]),
    ("BNS 318(4)", [("BNS", "318(4)")]),
    ("Section 173, BNSS", [("BNSS", "173")]),
    ("u/s 438 Cr.P.C.", [("CrPC", "438")]),
    ("Bharatiya Nyaya Sanhita, 2023, s. 318(4)", [("BNS", "318(4)")]),
    ("the BNS came into force in 2024", []),
])
def test_reference_formats(text, expected):
    assert referenced_provisions(text) == expected


def _redline(section: str, text: str, act: str = "IPC") -> Redline:
    return Redline(act=act, section=section, original_text="x", suggested_text=text, explanation="")


def test_plural_reference_with_invented_section_is_flagged():
    a = assess_citation("IPC", "379", CASE2, INDEX)
    r = verify_redline(_redline("379", "Sections 303(2) and 999 of the Bharatiya Nyaya Sanhita, 2023"), a, INDEX)
    assert not r.verified and "BNS 999" in r.verification_note


def test_short_form_invented_section_is_flagged():
    a = assess_citation("IPC", "379", CASE2, INDEX)
    assert not verify_redline(_redline("379", "now BNS 999"), a, INDEX).verified


def test_short_form_correct_section_is_verified():
    a = assess_citation("CrPC", "482", CASE2, INDEX)
    assert verify_redline(_redline("482", "under BNSS 528", act="CrPC"), a, INDEX).verified


def test_invented_equivalent_for_repealed_section_is_flagged():
    a = assess_citation("IPC", "377", CASE2, INDEX)
    r = verify_redline(_redline("377", "Section 303(2) of the BNS"), a, INDEX)
    assert not r.verified and "no equivalent" in r.verification_note


def test_grouped_redline_checks_each_target():
    assessments = [assess_citation("IPC", s, CASE2, INDEX) for s in ("379", "506")]
    wrong = _redline("379, 506", "Sections 303(2) and 351(3) of the BNS")  # engine says 351(2)
    [r] = verify_all([wrong], assessments, INDEX)
    assert not r.verified and "351(2)" in r.verification_note


def test_redline_not_requested_by_engine_is_dropped():
    a = assess_citation("IPC", "420", ExtractedCase(offence_date=date(2023, 10, 1)), INDEX)  # old law applies
    assert verify_all([_redline("420", "Section 318(4) of the BNS")], [a], INDEX) == []


def test_parse_redlines_tolerates_fences_and_prose():
    text = 'Here you go:\n```json\n{"redlines": [{"act": "CrPC", "section": "482", "original_text": "a", ' \
           '"suggested_text": "b", "explanation": "c", "sources": []}]}\n```'
    assert parse_redlines(text)[0].section == "482"
    with pytest.raises(ValueError):
        parse_redlines("no json here")


# --- in-place rewriting and target check (found on live-Gemini sentences, 20 Nov evening) ---

from app.models import ExtractedCitation, Status  # noqa: E402
from app.redline import rewrite_references, template_redlines  # noqa: E402

CASE1 = ExtractedCase(state="Maharashtra", offence_date=date(2023, 10, 10), fir_date=date(2023, 11, 14),
                      filing_date=date(2024, 8, 14), citations=[
    ExtractedCitation(act="Code of Criminal Procedure, 1973", section="438",
                      context="APPLICATION FOR ANTICIPATORY BAIL UNDER SECTION 438 OF THE CODE OF CRIMINAL PROCEDURE, 1973"),
    ExtractedCitation(act="Code of Criminal Procedure, 1973", section="439",
                      context="filed before this Hon'ble Court under Section 438 of the Code of Criminal Procedure, 1973, "
                              "as no prior bail application under Section 438 or Section 439 of the Code of Criminal "
                              "Procedure, 1973 has been filed."),
])


def _review_items():
    return [assess_citation("Code of Criminal Procedure, 1973", s, CASE1, INDEX) for s in ("438", "439")]


def test_uppercase_heading_is_rewritten_act_and_section():
    r = {x.section: x for x in template_redlines(CASE1, _review_items())}["438"]
    assert r.suggested_text == "APPLICATION FOR ANTICIPATORY BAIL UNDER SECTION 482 OF THE BHARATIYA NAGARIK SURAKSHA SANHITA, 2023"


def test_or_list_keeps_meaning_and_all_references_move():
    r = {x.section: x for x in template_redlines(CASE1, _review_items())}["439"]
    assert "under Section 482 of the Bharatiya Nagarik Suraksha Sanhita, 2023," in r.suggested_text
    assert "under Section 482 or Section 483 of the Bharatiya Nagarik Suraksha Sanhita, 2023 has been filed" in r.suggested_text


def test_previews_from_live_style_sentences_verify():
    items = _review_items()
    assert all(a.status == Status.NEEDS_REVIEW for a in items)
    previews = verify_all(template_redlines(CASE1, items), items, INDEX, statuses=(Status.NEEDS_REVIEW,))
    assert len(previews) == 2 and all(p.verified for p in previews)


def test_mixed_list_keeps_unmapped_section_under_old_act():
    a = assess_citation("CrPC", "438", CASE1, INDEX)
    out = rewrite_references("under Section 438 or Section 154 of the Code of Criminal Procedure, 1973", {("CrPC", "438"): a})
    assert out == ("under Section 154 of the Code of Criminal Procedure, 1973 or "
                   "Section 482 of the Bharatiya Nagarik Suraksha Sanhita, 2023")


def test_wrong_known_section_without_target_is_flagged():
    # The bug: '...SECTION 482 OF THE CODE OF CRIMINAL PROCEDURE' for CrPC 438 passed because CrPC 482 exists.
    a = assess_citation("CrPC", "438", CASE1, INDEX)
    bad = _redline("438", "UNDER SECTION 482 OF THE CODE OF CRIMINAL PROCEDURE, 1973", act="CrPC")
    r = verify_redline(bad, a, INDEX)
    assert not r.verified and "BNSS 482" in r.verification_note
