"""FastAPI app: JSON API under /api and the built React frontend at /."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import comparator, law_diff
from .config import FRONTEND_DIST, SAMPLES_DIR, settings, setup_logging
from .data_store import get_index, load_judgments
from .export_docx import build_report, report_filename
from .extract import document_text
from .gemini_client import is_configured as gemini_configured
from .models import AnalysisResult, Assessment, DocumentUpdate, ExtractedCase, HearingArgument, PrecedentImpact, Redline
from .pipeline import analyze
from .precedent_brief import NoPrecedentMatch, build_impact

setup_logging()
log = logging.getLogger("lexdiff")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_SUFFIXES = (".pdf", ".docx", ".txt")
SAMPLES = {
    "case1": ("case1_bail_2023_offence_fir_pre_july.pdf", "Anticipatory bail: FIR before July 2024 (Needs review)"),
    "case1b": ("case1b_bail_2023_offence_fir_post_july.pdf", "Same bail, FIR after July 2024 (one date changed)"),
    "case2": ("case2_quashing_post_july_2024.pdf", "Quashing petition: offence after July 2024"),
    "writ1": ("writ1_university_reentry.pdf", "Beyond criminal law: university re-entry writ"),
    "writ2": ("writ2_bombay_hc_attendance_pre_sc.docx", "Bombay HC writ: LL.B. attendance detention (Pre-SC order)"),
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Load the law data once at startup (BigQuery, or the CSV fallback)."""
    idx = get_index()
    judgments = load_judgments()["judgments"]
    log.info("LexDiff ready: %d law rows from %s; %d judgment records; Gemini configured: %s",
             len(idx.rows), idx.source, len(judgments), gemini_configured())
    yield


app = FastAPI(title="LexDiff API", version="0.2.0", lifespan=lifespan,
              description="Version control for Indian law: version-aware review of legal documents.")


@app.exception_handler(Exception)
async def unhandled_error(request: Request, err: Exception) -> JSONResponse:
    """Last line of defence: log the bug, give the UI a friendly JSON message instead of a bare 500."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on our side. Please try again."})


def _analyze_or_422(name: str, data: bytes, use_cache: bool = True) -> AnalysisResult:
    """Run the pipeline; turn an unreadable document into a clear 422 instead of a crash."""
    try:
        return analyze(name, data, use_cache=use_cache)
    except Exception as err:  # noqa: BLE001 - every step has its own fallback; this is the safety net
        log.exception("Analysis failed for %s", name)
        raise HTTPException(422, "Could not read this document. Try a text-based PDF or a .docx file.") from err


@app.get("/api/health")
def health() -> dict:
    """Deploy smoke test: expect law_source == "bigquery" and gemini_configured == true on Cloud Run."""
    idx = get_index()
    return {"status": "ok", "law_rows": len(idx.rows), "law_source": idx.source,
            "verified_rows": sum(r.verified for r in idx.rows),
            "gemini_configured": gemini_configured(),
            "models": {"extract": settings.model_extract, "reason": settings.model_reason,
                       "fallback": settings.model_fallback}}


@app.get("/api/samples")
def samples() -> list[dict]:
    return [{"id": k, "label": label, "available": (SAMPLES_DIR / f).exists()} for k, (f, label) in SAMPLES.items()]


@app.post("/api/analyze/sample/{sample_id}", response_model=AnalysisResult)
def analyze_sample(sample_id: str) -> AnalysisResult:
    if sample_id not in SAMPLES:
        raise HTTPException(404, "Unknown sample")
    path = SAMPLES_DIR / SAMPLES[sample_id][0]
    if not path.exists():
        raise HTTPException(404, f"Sample file missing: {path.name}")
    return _analyze_or_422(path.name, path.read_bytes())


@app.post("/api/analyze", response_model=AnalysisResult)
async def analyze_upload(file: UploadFile = File(...)) -> AnalysisResult:  # noqa: B008 - FastAPI idiom
    name = (file.filename or "upload").lower()
    if not name.endswith(ALLOWED_SUFFIXES):
        raise HTTPException(415, "Upload a PDF, DOCX or TXT file")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")
    if not data:
        raise HTTPException(400, "The file is empty")
    # Gemini calls block for seconds: run them off the event loop so other requests stay responsive.
    # Uploaded files are processed in memory only: nothing from them is cached or written to disk.
    return await run_in_threadpool(_analyze_or_422, name, data, False)


@app.get("/api/law/{act}/{section}")
def get_law(act: str, section: str) -> dict:
    d = law_diff.diff(act, section)
    if d is None:
        raise HTTPException(404, "Provision not in LexDiff's verified data")
    return d


@app.get("/api/law/{act}/{section}/explain")
def explain_law(act: str, section: str) -> dict:
    return law_diff.explain(act, section)


@app.get("/api/compare/liquor")
def compare_liquor() -> dict:
    """Deterministic comparison matrix, straight from data/state_comparator.json."""
    return comparator.load_comparator()


@app.get("/api/compare/liquor/impact")
def compare_liquor_impact(from_state: str = "BR", to_state: str = "UP") -> dict:
    """Gemini Drafting Impact Summary (grounded only on the two states' records; cached)."""
    try:
        return comparator.drafting_impact(from_state, to_state)
    except comparator.UnknownState as err:
        raise HTTPException(404, f"Unknown or invalid state: {err}") from err


@app.get("/api/judgments")
def judgments() -> dict:
    """Verified higher-court judgment records used by Precedent Impact."""
    return load_judgments()


class ImpactRequest(BaseModel):
    sample_id: str | None = None          # a bundled sample, or:
    case: ExtractedCase | None = None     # facts from a previous /api/analyze call
    document_text: str = ""               # and the document's text (citation contexts are enough)
    judgment_id: str | None = None        # default: the first binding order that matches


@app.post("/api/precedents/impact", response_model=PrecedentImpact)
def precedent_impact(req: ImpactRequest) -> PrecedentImpact:
    """Petition redlines and next-hearing arguments for a binding higher-court order (cached by content hash)."""
    if req.sample_id:
        if req.sample_id not in SAMPLES:
            raise HTTPException(404, "Unknown sample")
        path = SAMPLES_DIR / SAMPLES[req.sample_id][0]
        result = _analyze_or_422(path.name, path.read_bytes())
        case, text, assessments = result.case, document_text(path.name, path.read_bytes()), result.assessments
    elif req.case is not None:
        case, text, assessments = req.case, req.document_text, []
    else:
        raise HTTPException(422, "Send a sample_id, or a case with its document_text")
    try:
        # Cache only bundled samples; briefs built from uploaded text are never kept.
        return build_impact(case, text, req.judgment_id, assessments, use_cache=bool(req.sample_id))
    except NoPrecedentMatch as err:
        raise HTTPException(404, "No binding higher-court order in LexDiff's records affects this document") from err


class ExportRequest(BaseModel):
    title: str
    source_name: str | None = None  # uploaded file name or sample title; names the downloaded file
    report_type: Literal["redline", "precedent"] = "redline"
    assessments: list[Assessment]
    accepted: list[Redline]
    previews: list[Redline] = []  # Needs-review "if the court applies the new code" wording, shown not applied
    precedent_title: str | None = None
    precedent_updates: list[DocumentUpdate] = []   # accepted Precedent Impact redlines
    hearing_arguments: list[HearingArgument] = []  # next-hearing oral arguments


@app.post("/api/export")
def export(req: ExportRequest) -> Response:
    content = build_report(req.title, req.assessments, req.accepted, req.previews,
                           req.precedent_title, req.precedent_updates, req.hearing_arguments, req.report_type)
    filename = report_filename(req.report_type, req.source_name or req.title)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-LexDiff-Filename": filename},
    )


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def api_not_found(path: str) -> JSONResponse:
    """Unknown API paths get a JSON 404, never the HTML app shell."""
    return JSONResponse(status_code=404, content={"detail": f"Unknown API endpoint: /api/{path}"})


# ---------- frontend (served from the same container: no CORS) ----------
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        """Serve real files from the build (e.g. favicon), otherwise the React app shell."""
        candidate = (FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
