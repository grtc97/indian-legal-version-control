"""Precedent Impact: deterministic matcher, verifier, API and export (Gemini stubbed in conftest.py)."""
import io
from datetime import date
from pathlib import Path

import docx
from fastapi.testclient import TestClient

from app.extract import document_text, extract_with_regex
from app.main import app
from app.models import ExtractedCase
from app.precedent_brief import build_impact, unknown_citations, verify_brief
from app.precedent_engine import BINDING_ART_141, BINDING_HC, PERSUASIVE_ONLY, binding_status, match_precedents

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
client = TestClient(app)


def _sample(name: str) -> tuple[ExtractedCase, str]:
    text = document_text(name, (SAMPLES / name).read_bytes())
    return extract_with_regex(text), text


def test_writ2_matches_sc_order_as_binding_and_delhi_hc_as_persuasive():
    case, text = _sample("writ2_bombay_hc_attendance_pre_sc.docx")
    [m] = match_precedents(case, text)
    assert m.judgment_id == "sc_prakruthi_jain_2026" and m.binding_status == BINDING_ART_141
    relied = {a.case_title: a.binding_status for a in m.relied_on_authorities}
    assert relied == {"In Re: Suicide Committed by Sushant Rohilla": PERSUASIVE_ONLY}
    assert m.subsequent_hc_confirmation.id == "bom_aniruddha_gursal_2026"


def test_criminal_bail_case_does_not_trigger_attendance_judgment():
    case, text = _sample("case1_bail_2023_offence_fir_pre_july.docx")
    assert match_precedents(case, text) == []


def test_document_that_already_cites_the_order_after_it_is_not_flagged():
    case, text = _sample("writ2_bombay_hc_attendance_pre_sc.docx")
    later = case.model_copy(update={"filing_date": date(2026, 8, 1)})
    assert match_precedents(later, text + " Prakruthi Jain v. Bar Council of India") == []


def test_binding_hierarchy_rules():
    assert binding_status("SC", None, "Maharashtra") == BINDING_ART_141
    assert binding_status("HC", "Maharashtra", "Maharashtra") == BINDING_HC
    assert binding_status("HC", "Delhi", "Maharashtra") == PERSUASIVE_ONLY


def test_verifier_blocks_invented_citations():
    assert unknown_citations("Prakruthi Jain v. Bar Council of India, W.P.(C) No. 31 of 2025; 2026 LiveLaw (Bom) 374") == []
    bad = unknown_citations("as held in Rohit Kumar v. State of Haryana, (2021) 3 SCC 45 and 2019 SCC OnLine Del 123")
    assert len(bad) == 3
    case, text = _sample("writ2_bombay_hc_attendance_pre_sc.docx")
    impact = build_impact(case, text)
    forged = impact.next_hearing_arguments[0].model_copy(update={"authority_cited": "Rohit Kumar v. State of Haryana, (2021) 3 SCC 45"})
    from app.models import PrecedentBriefDraft
    checked = verify_brief(PrecedentBriefDraft(why_it_impacts_case="", binding_hierarchy_note="",
                                               document_updates=[], next_hearing_arguments=[forged]))
    assert not checked.next_hearing_arguments[0].verified


def test_fallback_brief_is_complete_and_verified():
    case, text = _sample("writ2_bombay_hc_attendance_pre_sc.docx")
    impact = build_impact(case, text)
    assert 2 <= len(impact.document_updates) <= 3 and len(impact.next_hearing_arguments) == 4
    assert all(c.verified for c in impact.document_updates + impact.next_hearing_arguments)
    assert impact.subsequent_hc_outcome.citation == "2026 LiveLaw (Bom) 374"
    assert [s.step for s in impact.audit_trace] == ["Precedent matcher", "Precedent brief (function calling)", "Precedent verifier"]


def test_api_writ2_alert_and_impact_and_judgments():
    body = client.post("/api/analyze/sample/writ2").json()
    assert [a["judgment_id"] for a in body["precedent_alerts"]] == ["sc_prakruthi_jain_2026"]
    assert client.post("/api/analyze/sample/case1").json()["precedent_alerts"] == []
    assert len(client.get("/api/judgments").json()["judgments"]) == 2
    impact = client.post("/api/precedents/impact", json={"sample_id": "writ2"}).json()
    assert impact["match"]["binding_status"] == BINDING_ART_141 and len(impact["next_hearing_arguments"]) == 4
    assert client.post("/api/precedents/impact", json={"sample_id": "case1"}).status_code == 404


def test_export_includes_accepted_precedent_updates_and_arguments():
    impact = client.post("/api/precedents/impact", json={"sample_id": "writ2"}).json()
    r = client.post("/api/export", json={"title": "writ2", "assessments": impact["assessments"], "accepted": [],
                                         "precedent_title": impact["match"]["case_title"],
                                         "precedent_updates": impact["document_updates"][:1],
                                         "hearing_arguments": impact["next_hearing_arguments"]})
    assert r.status_code == 200
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs)
    assert "Petition updates (accepted)" in text and "Next-hearing oral arguments" in text
    assert "Rebuttal:" in text and "Prakruthi Jain v. Bar Council of India" in text


def test_gemini_shape_variations_are_accepted():
    # Seen live on 20 Nov: sources as one string; document updates without title/explanation.
    from app.models import PrecedentBriefDraft
    from app.redline import parse_redlines
    [r] = parse_redlines('{"redlines": [{"act": "IPC", "section": "379", "original_text": "a", "suggested_text": "b",'
                         ' "explanation": "c", "sources": "BNS, 2023, s.303(2); IPC, 1860, s.379"}]}')
    assert r.sources == ["BNS, 2023, s.303(2)", "IPC, 1860, s.379"]
    draft = PrecedentBriefDraft.model_validate({"why_it_impacts_case": "w", "binding_hierarchy_note": "b",
        "document_updates": [{"original_text": "x", "suggested_text": "Prakruthi Jain v. Bar Council of India applies.",
                              "authorities": "Prakruthi Jain v. Bar Council of India"}],
        "next_hearing_arguments": []})
    checked = verify_brief(draft)
    assert checked.document_updates[0].title == "Petition update 1" and checked.document_updates[0].verified
