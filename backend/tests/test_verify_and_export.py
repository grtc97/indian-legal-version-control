"""Tests for the verifier, regex fallback, template redlines and .docx export."""
from datetime import date

from app.applicability import assess_citation
from app.data_store import load_csv, normalize_act, normalize_section
from app.export_docx import build_report
from app.extract import extract_with_regex
from app.models import ExtractedCase, ExtractedCitation, Redline, Status
from app.redline import template_redline
from app.verify import verify_redline

INDEX = load_csv()
CASE2 = ExtractedCase(state="Maharashtra", offence_date=date(2024, 8, 18), fir_date=date(2024, 8, 20),
                      filing_date=date(2024, 10, 10),
                      citations=[ExtractedCitation(act="Code of Criminal Procedure, 1973", section="482",
                                                   context="under Section 482 of the Code of Criminal Procedure, 1973")])


def test_normalizers():
    assert normalize_act("Indian Penal Code, 1860") == "IPC"
    assert normalize_act("Cr.P.C.") == "CrPC"
    assert normalize_section("Section 41-A") == "41A"
    assert normalize_section("Art. 226") == "Article 226"


def test_verifier_rejects_hallucinated_section():
    a = assess_citation("CrPC", "482", CASE2, INDEX)
    bad = Redline(act="CrPC", section="482", original_text="x",
                  suggested_text="Section 999 of the Bharatiya Nagarik Suraksha Sanhita", explanation="")
    assert verify_redline(bad, a, INDEX).verified is False


def test_verifier_accepts_correct_section():
    a = assess_citation("CrPC", "482", CASE2, INDEX)
    good = Redline(act="CrPC", section="482", original_text="x",
                   suggested_text="under Section 528 of the Bharatiya Nagarik Suraksha Sanhita, 2023", explanation="")
    assert verify_redline(good, a, INDEX).verified is True


def test_template_redline_swaps_reference():
    a = assess_citation("CrPC", "482", CASE2, INDEX)
    r = template_redline(CASE2, a)
    assert "528" in r.suggested_text and "Bharatiya Nagarik Suraksha Sanhita" in r.suggested_text
    assert verify_redline(r, a, INDEX).verified


def test_regex_fallback_finds_citations():
    text = ("offences punishable under Sections 420, 406, and 120B of the Indian Penal Code, 1860 "
            "and Section 41A of the Code of Criminal Procedure, 1973; Article 226 of the Constitution")
    found = {(normalize_act(c.act), normalize_section(c.section)) for c in extract_with_regex(text).citations}
    assert {("IPC", "420"), ("IPC", "406"), ("IPC", "120B"), ("CrPC", "41A"),
            ("Constitution", "Article 226")} <= found


def test_export_report_is_docx():
    a = assess_citation("CrPC", "482", CASE2, INDEX)
    data = build_report("case2", [a], [template_redline(CASE2, a)])
    assert data[:2] == b"PK"  # .docx is a zip file
    assert a.status == Status.RENUMBERED
