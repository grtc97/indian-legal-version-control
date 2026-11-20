"""Tests for the audit trace, the comparator drafting summary and the Needs Lawyer Review export.

Gemini is stubbed out in conftest.py, so these tests never make network or paid calls.
"""
import io
import logging
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import comparator
from app.applicability import assess_citation
from app.audit import timed_step, tool_calls_from_response
from app.data_store import load_csv
from app.export_docx import build_report
from app.models import ExtractedCase, Status, TraceStep
from app.pipeline import analyze

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
INDEX = load_csv()
logging.disable(logging.WARNING)


# ---------- audit trace ----------

def test_timed_step_records_latency_and_failure():
    steps: list[TraceStep] = []
    with timed_step(steps, "ok-step") as s:
        s.detail = "done"
    with pytest.raises(RuntimeError), timed_step(steps, "bad-step"):
        raise RuntimeError("boom")
    assert [s.step for s in steps] == ["ok-step", "bad-step"]
    assert steps[0].status == "ok" and steps[1].status == "failed"
    assert all(s.latency_ms >= 0 for s in steps)


def test_tool_calls_read_from_function_calling_history():
    call = SimpleNamespace(function_call=SimpleNamespace(name="lookup_section", args={"act": "IPC", "section": "420"}))
    resp = SimpleNamespace(automatic_function_calling_history=[SimpleNamespace(parts=[call, SimpleNamespace(function_call=None)])])
    assert tool_calls_from_response(resp) == ["lookup_section(IPC, 420)"]
    assert tool_calls_from_response(object()) == []  # unknown SDK shape never breaks the trace


def test_pipeline_trace_without_gemini():
    path = SAMPLES / "case2_quashing_post_july_2024.docx"
    if not path.exists():
        pytest.skip("sample missing")
    result = analyze(path.name, path.read_bytes(), use_cache=False)
    steps = {s.step: s for s in result.audit_trace}
    assert list(steps) == ["Law data", "Extract", "Applicability Engine", "Redlines (function calling)", "Verifier"]
    assert steps["Extract"].status == "fallback" and steps["Extract"].model is None
    assert steps["Redlines (function calling)"].status == "fallback"
    assert steps["Law data"].source == "csv"
    assert result.total_latency_ms >= 0 and result.redlines


# ---------- comparator ----------

def test_comparator_falls_back_to_curated_checklist():
    out = comparator.drafting_impact("br", "up")
    assert out["status"] == "fallback" and out["model"] is None
    assert out["from_state"] == "BR" and "Bihar" in out["summary"]


def test_comparator_rejects_unknown_state():
    with pytest.raises(comparator.UnknownState):
        comparator.drafting_impact("BR", "XX")
    with pytest.raises(comparator.UnknownState):
        comparator.drafting_impact("BR", "BR")


# ---------- export ----------

def test_export_lists_contested_items_for_lawyer_review():
    import docx

    case1 = ExtractedCase(state="Maharashtra", offence_date=date(2023, 10, 5), fir_date=date(2023, 11, 14),
                          filing_date=date(2024, 8, 14))
    a = assess_citation("CrPC", "438", case1, INDEX)
    assert a.status == Status.NEEDS_REVIEW
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(build_report("case1", [a], []))).paragraphs)
    assert "Needs Lawyer Review" in text and "438" in text and "Bombay High Court" in text
