"""HTTP-level tests of the FastAPI app (Gemini stubbed out in conftest.py).

Includes regression tests for bugs found in review: a corrupt .docx crashed with
a 500, unknown /api paths returned the HTML app with 200, and exporting a redline
with an empty explanation crashed with a 500.
"""
import io

import docx
import pytest
from fastapi.testclient import TestClient

from app.config import load_dotenv
from app.main import app

client = TestClient(app)


def test_health_reports_source_and_gemini():
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["law_rows"] > 0
    assert h["law_source"] in {"bigquery", "csv"}
    assert isinstance(h["gemini_configured"], bool) and set(h["models"]) == {"extract", "reason", "fallback"}


def test_samples_listed():
    ids = {s["id"] for s in client.get("/api/samples").json()}
    assert {"case1", "case1b", "case2", "writ1"} <= ids


@pytest.mark.parametrize("sample, citation, status", [
    ("case1", "CrPC 438", "Needs review"),
    ("case1b", "CrPC 438", "Renumbered"),
    ("case2", "IPC 377", "Repealed / no equivalent"),
    ("writ1", "Constitution Article 226", "Valid"),
])
def test_analyze_sample(sample, citation, status):
    r = client.post(f"/api/analyze/sample/{sample}")
    assert r.status_code == 200
    body = r.json()
    statuses = {f"{a['act']} {a['section']}": a["status"] for a in body["assessments"]}
    assert statuses[citation] == status
    steps = [s["step"] for s in body["audit_trace"]]
    assert steps == ["Law data", "Extract", "Applicability Engine", "Redlines (function calling)", "Verifier"]


def test_case1_warns_lawyer_about_review_items():
    body = client.post("/api/analyze/sample/case1").json()
    assert any("need your review" in w for w in body["warnings"])


def test_unknown_sample_404():
    assert client.post("/api/analyze/sample/nope").status_code == 404


@pytest.mark.parametrize("name, data, code", [
    ("notes.exe", b"x", 415),
    ("empty.pdf", b"", 400),
    ("big.pdf", b"0" * (10 * 1024 * 1024 + 1), 413),
])
def test_upload_rejections(name, data, code):
    r = client.post("/api/analyze", files={"file": (name, data)})
    assert r.status_code == code and "detail" in r.json()


def test_corrupt_docx_is_handled_not_500():
    r = client.post("/api/analyze", files={"file": ("broken.docx", b"not really a docx")})
    assert r.status_code == 200
    assert any("No statutory citations" in w for w in r.json()["warnings"])


def test_txt_upload_end_to_end():
    text = (b"Sections 379 and 506 of the IPC. The offence occurred on 18 August 2024. "
            b"FIR registered on 20 August 2024. filed on 10 October 2024. Maharashtra")
    body = client.post("/api/analyze", files={"file": ("note.txt", text)}).json()
    assert {a["section"]: a["status"] for a in body["assessments"]} == {"379": "Changed", "506": "Renumbered"}


def test_unknown_api_path_is_json_404():
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_law_diff_and_explain_fallback():
    assert client.get("/api/law/IPC/420").json()["new"]["section"] == "318(4)"
    assert client.get("/api/law/IPC/999").status_code == 404
    explained = client.get("/api/law/IPC/406/explain").json()
    assert explained["model"] == "curated data" and "3 to 5 years" in explained["explanation"]


def test_comparator_endpoints():
    assert "BR" in client.get("/api/compare/liquor").json()["states"]
    assert client.get("/api/compare/liquor/impact", params={"from_state": "BR", "to_state": "UP"}).status_code == 200
    assert client.get("/api/compare/liquor/impact", params={"from_state": "BR", "to_state": "XX"}).status_code == 404


def test_export_with_empty_explanation_returns_docx():
    body = client.post("/api/analyze/sample/case2").json()
    accepted = [{**r, "explanation": ""} for r in body["redlines"]]
    r = client.post("/api/export", json={"title": "case2", "assessments": body["assessments"], "accepted": accepted})
    assert r.status_code == 200
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs)
    assert "Accepted changes" in text and "Needs Lawyer Review" in text


def test_load_dotenv_strips_quotes_and_never_overrides(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('LEXDIFF_T1= "quoted value" \n# comment\nLEXDIFF_T2=new\nLEXDIFF_EMPTY=\n')
    monkeypatch.setenv("LEXDIFF_T2", "already-set")
    monkeypatch.delenv("LEXDIFF_T1", raising=False)
    assert load_dotenv(env) == 1
    import os
    assert os.environ["LEXDIFF_T1"] == "quoted value" and os.environ["LEXDIFF_T2"] == "already-set"
    monkeypatch.delenv("LEXDIFF_T1")


# --- review fixes (20 Nov evening): Needs-review previews, comparator data, export ---

def test_case1_has_verified_bnss_previews_but_no_redlines():
    body = client.post("/api/analyze/sample/case1").json()
    assert body["redlines"] == []
    previews = {p["section"]: p for p in body["review_previews"]}
    assert set(previews) == {"438", "41A", "439"}
    assert all(p["verified"] for p in previews.values())
    assert "482" in previews["438"]["suggested_text"] and "35(3)" in previews["41A"]["suggested_text"]


def test_case2_has_no_previews():
    assert client.post("/api/analyze/sample/case2").json()["review_previews"] == []


def test_export_includes_previews_in_review_section():
    body = client.post("/api/analyze/sample/case1").json()
    r = client.post("/api/export", json={"title": "case1", "assessments": body["assessments"], "accepted": [],
                                         "previews": body["review_previews"]})
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(r.content)).paragraphs)
    assert "If your court applies the new code" in text and "Section 482 of the Bharatiya" in text


def test_comparator_data_has_no_placeholders_and_links_sources():
    raw = client.get("/api/compare/liquor").text
    assert "VERIFY" not in raw
    data = client.get("/api/compare/liquor").json()
    for state in data["states"].values():
        assert state["sources"] and all(s["url"].startswith("https://") for s in state["sources"])
        assert state["key_sections"]


def test_comparator_directions_give_different_checklists():
    br_up = client.get("/api/compare/liquor/impact", params={"from_state": "BR", "to_state": "UP"}).json()
    up_br = client.get("/api/compare/liquor/impact", params={"from_state": "UP", "to_state": "BR"}).json()
    assert br_up["checklist"] and up_br["checklist"] and br_up["checklist"] != up_br["checklist"]
    assert "Uttar Pradesh" in br_up["summary"].splitlines()[0]


# --- download naming (21 Nov) ---

def test_report_filename_pattern():
    from datetime import datetime

    from app.export_docx import IST, report_filename, source_slug
    when = datetime(2026, 11, 21, 0, 45, tzinfo=IST)
    assert report_filename("redline", "Bail Application (Sharma) final.pdf", when) == \
        "LexDiff_Redline-Report_Bail-Application-Sharma-final_2026-11-21_0045.docx"
    assert report_filename("precedent", "Bombay HC writ: LL.B. attendance detention (Pre-SC order)", when).startswith(
        "LexDiff_Precedent-Brief_Bombay-HC-writ-LL-B-attendance-detention-Pre-SC-order_")
    assert source_slug("../../etc/passwd") == "etc-passwd" and source_slug("") == "Document"
    assert len(source_slug("x" * 200)) == 60


def test_export_sends_named_file():
    body = client.post("/api/analyze/sample/case2").json()
    r = client.post("/api/export", json={"title": "Quashing petition", "source_name": "Quashing petition, Bombay HC.docx",
                                         "assessments": body["assessments"], "accepted": body["redlines"]})
    name = r.headers["x-lexdiff-filename"]
    assert name.startswith("LexDiff_Redline-Report_Quashing-petition-Bombay-HC_") and name.endswith(".docx")
    assert f'filename="{name}"' in r.headers["content-disposition"]
    doc = docx.Document(io.BytesIO(r.content))
    assert "Review summary" in [p.text for p in doc.paragraphs]
    summary = {row.cells[0].text: row.cells[1].text for row in doc.tables[0].rows}
    assert summary["Citations audited"] == "5" and summary["Changes accepted by counsel"] == "3"


def test_cached_result_reports_current_law_data_source(monkeypatch):
    from app import pipeline
    from app.data_store import LawIndex
    client.post("/api/analyze/sample/case2")  # fills the (test) cache only if not degraded; force a hit instead:
    first = pipeline.analyze("x.txt", b"Section 482 of the Code of Criminal Procedure, 1973", use_cache=False)
    monkeypatch.setattr(pipeline, "get_index", lambda: LawIndex(rows=[], source="bigquery"))
    hit = pipeline._cached_result(first, 1)
    law = [s for s in hit.audit_trace if s.step == "Law data"][0]
    assert law.source == "bigquery" and law.status == "ok" and hit.audit_trace[0].step == "Cache"


def test_uploads_are_never_cached(monkeypatch):
    from app import cache
    from app import pipeline as pl
    calls = []
    real = pl.analyze
    def spy(name, data, use_cache=True):
        calls.append(use_cache)
        return real(name, data, use_cache=use_cache)
    monkeypatch.setattr("app.main.analyze", spy)
    text = b"Section 482 of the Code of Criminal Procedure, 1973. offence on 18 August 2024. filed on 10 October 2024."
    assert client.post("/api/analyze", files={"file": ("x.txt", text)}).status_code == 200
    assert calls == [False]
    assert not list(cache.CACHE_DIR.glob("*.json")) if cache.CACHE_DIR.exists() else True


def test_report_heading_matches_report_type():
    """Regression: the Precedent Brief .docx was titled "LexDiff redline report"."""
    import io

    import docx

    from app.export_docx import build_report

    def heading(report_type: str) -> str:
        return docx.Document(io.BytesIO(build_report("writ2", [], [], report_type=report_type))).paragraphs[0].text

    assert heading("redline") == "LexDiff redline report"
    assert heading("precedent") == "LexDiff precedent brief"
    assert heading("unknown") == "LexDiff redline report"
