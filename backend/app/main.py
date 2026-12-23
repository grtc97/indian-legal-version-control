"""FastAPI app: JSON API under /api and the built React frontend at /."""
from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from . import auth, gemini_client, goodlaw, law_diff, on_date, ratelimit, signoffs, usage, watch
from .config import FRONTEND_DIST, SAMPLES_DIR, settings, setup_logging
from .data_store import get_index, precedent_records
from .export_docx import build_report, report_filename
from .extract import document_text
from .gemini_client import is_configured as gemini_configured
from .models import AnalysisResult, Assessment, AuthorityReport, DocumentUpdate, ExtractedCase, HearingArgument, PrecedentImpact, Redline
from .pipeline import analyze
from .precedent_brief import NoPrecedentMatch, build_impact
from .store import StoreError
from .tracked_changes import TrackedResult, apply_tracked_changes

setup_logging()
log = logging.getLogger("lexdiff")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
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
    judgments = precedent_records()
    gemini_client.set_guard(usage.claim_ai_call)  # every Gemini call the site makes counts towards the daily limit
    log.info("LexDiff ready: %d law events from %s; %d judgment records; Gemini configured: %s",
             len(idx.events), idx.source, len(judgments), gemini_configured())
    yield
    gemini_client.set_guard(None)


app = FastAPI(title="LexDiff API", version="0.2.0", lifespan=lifespan,
              description="Version control for Indian law: version-aware review of legal documents.")


@app.exception_handler(Exception)
async def unhandled_error(request: Request, err: Exception) -> JSONResponse:
    """Last line of defence: log the bug, give the UI a friendly JSON message instead of a bare 500."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on our side. Please try again."})


@app.exception_handler(StoreError)
async def storage_error(_: Request, err: StoreError) -> JSONResponse:
    """store.py has logged the cause."""
    return JSONResponse(status_code=503, content={"detail": "Accounts and saved work are unavailable right now. Please try again."})


@app.exception_handler(usage.LimitReached)
async def limit_reached(_: Request, err: usage.LimitReached) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": str(err)})


@app.middleware("http")
async def private_responses(request: Request, call_next):  # noqa: ANN001, ANN201 - Starlette's signature
    """Answers to a signed-in person must not be kept by a shared cache (Firebase Hosting sits in front)."""
    response = await call_next(request)
    if request.url.path.startswith("/api/") and "authorization" in request.headers:
        response.headers["Cache-Control"] = "private, no-store"
    return response


@app.middleware("http")
async def per_visitor_limit(request: Request, call_next):  # noqa: ANN001, ANN201 - Starlette's signature
    """The endpoints that can call Gemini, per visitor and minute (ratelimit.py)."""
    return ratelimit.refuse_if_too_fast(request) or await call_next(request)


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
    return {"status": "ok", "law_rows": len(idx.events), "law_source": idx.source,
            "verified_rows": sum(r.verified for r in idx.events),
            "gemini_configured": gemini_configured(),
            "ai": usage.ai_state(),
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
async def analyze_upload(file: UploadFile = File(...), user: auth.User = Depends(auth.signed_in)) -> AnalysisResult:
    """A signed-in user's document. Counts towards their daily limit."""
    name = (file.filename or "upload").lower()
    if not name.endswith(ALLOWED_SUFFIXES):
        raise HTTPException(415, "Upload a PDF, DOCX or TXT file")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 10 MB)")
    if not data:
        raise HTTPException(400, "The file is empty")
    await run_in_threadpool(usage.claim_scan, user.username)
    # Gemini calls block for seconds: run them off the event loop so other requests stay responsive.
    # Uploaded files are processed in memory only: nothing from them is cached or written to disk.
    return await run_in_threadpool(_analyze_or_422, name, data, False)


@app.get("/api/law/{act}/{section}")
def get_law(act: str, section: str, state: str | None = None) -> dict:
    """Old vs new text and the section's timeline; `state` adds that state's own changes and hides other states'."""
    d = law_diff.diff(act, section, state)
    if d is None:
        raise HTTPException(404, "Provision not in LexDiff's verified data")
    return d


@app.get("/api/law/{act}/{section}/explain")
def explain_law(act: str, section: str, user: auth.User | None = Depends(auth.optional_user)) -> dict:
    """Visitors get a saved explanation or the curated note; a new Gemini explanation needs an account."""
    return law_diff.explain(act, section, allow_ai=user is not None)


@app.get("/api/on-date")
def law_on_date(act: str, section: str, day: date, state: str | None = None) -> dict:
    """What a section said on a given day."""
    if not 1 <= len(section.strip()) <= 80 or not 1 <= len(act.strip()) <= 120:
        raise HTTPException(422, "Give an Act and a section")
    return on_date.answer(act, section, day, state)


@app.get("/api/authorities", response_model=AuthorityReport)
def authorities(q: str, state: str | None = None) -> AuthorityReport:
    """Is this precedent still good law? `q` is a case name or citation."""
    if not 4 <= len(q.strip()) <= 300:
        raise HTTPException(422, "Type at least four letters of the case name, or its citation")
    return goodlaw.search(q, state)


@app.get("/api/judgments")
def judgments() -> dict:
    """Verified higher-court judgment records used by Precedent Impact."""
    return {"judgments": precedent_records()}


class ImpactRequest(BaseModel):
    sample_id: str | None = None          # a bundled sample, or:
    case: ExtractedCase | None = None     # facts from a previous /api/analyze call
    document_text: str = ""               # and the document's text (citation contexts are enough)
    judgment_id: str | None = None        # default: the first binding order that matches


@app.post("/api/precedents/impact", response_model=PrecedentImpact)
def precedent_impact(req: ImpactRequest, user: auth.User | None = Depends(auth.optional_user)) -> PrecedentImpact:
    """Petition redlines and next-hearing arguments for a binding higher-court order (cached by content hash)."""
    if req.sample_id:
        if req.sample_id not in SAMPLES:
            raise HTTPException(404, "Unknown sample")
        path = SAMPLES_DIR / SAMPLES[req.sample_id][0]
        result = _analyze_or_422(path.name, path.read_bytes())
        case, text, assessments = result.case, document_text(path.name, path.read_bytes()), result.assessments
    elif user is None:
        raise HTTPException(401, "Please sign in")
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
    state: str | None = None        # the case's state: keeps other states' amendments out of the section histories
    assessments: list[Assessment]
    accepted: list[Redline]
    previews: list[Redline] = []  # Needs-review "if the court applies the new code" wording, shown not applied
    precedent_title: str | None = None
    precedent_updates: list[DocumentUpdate] = []   # accepted Precedent Impact redlines
    hearing_arguments: list[HearingArgument] = []  # next-hearing oral arguments


@app.post("/api/export")
def export(req: ExportRequest) -> Response:
    histories = {f"{a.act} {a.section}": law_diff.history(a.act, a.section, req.state) for a in req.assessments}
    content = build_report(req.title, req.assessments, req.accepted, req.previews,
                           req.precedent_title, req.precedent_updates, req.hearing_arguments, req.report_type, histories)
    filename = report_filename(req.report_type, req.source_name or req.title)
    return Response(
        content,
        media_type=DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-LexDiff-Filename": filename},
    )


async def _original_docx(file: UploadFile | None, sample_id: str | None, user: auth.User | None) -> tuple[str, bytes]:
    """The Word file to edit: sent again by the browser (uploads are never stored), or a sample's .docx version."""
    if file is not None:
        if user is None:
            raise HTTPException(401, "Please sign in")
        name = file.filename or "document.docx"
        if not name.lower().endswith(".docx"):
            raise HTTPException(415, "Tracked changes need the original Word file (.docx)")
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File too large (max 10 MB)")
        return name, data
    if sample_id not in SAMPLES:
        raise HTTPException(404, "Send a Word file or a known sample")
    path = (SAMPLES_DIR / SAMPLES[sample_id][0]).with_suffix(".docx")
    if not path.exists():
        raise HTTPException(404, f"Sample file missing: {path.name}")
    return path.name, path.read_bytes()


def _apply_or_422(name: str, data: bytes, redlines: list[Redline]) -> TrackedResult:
    try:
        return apply_tracked_changes(data, redlines)
    except Exception as err:  # noqa: BLE001 - corrupt or password-protected .docx
        log.exception("Tracked changes failed for a .docx (%d bytes)", len(data))
        raise HTTPException(422, "Could not edit this Word file. Use the redline report instead.") from err


@app.post("/api/export/tracked")
async def export_tracked(accepted: str = Form(...), sample_id: str | None = Form(None),
                         file: UploadFile | None = File(None),
                         user: auth.User | None = Depends(auth.optional_user)) -> Response:
    """The lawyer's own Word file with the accepted redlines as tracked changes. `X-LexDiff-Tracked` says what was placed."""
    try:
        redlines = TypeAdapter(list[Redline]).validate_json(accepted)
    except ValidationError as err:
        raise HTTPException(422, "The accepted changes could not be read") from err
    if not redlines:
        raise HTTPException(422, "Accept at least one change first")
    name, data = await _original_docx(file, sample_id, user)
    done = await run_in_threadpool(_apply_or_422, name, data, redlines)
    if not done.placed:
        raise HTTPException(422, "None of the accepted changes could be matched to the text of this Word file. "
                                 "Use the redline report instead.")
    filename = report_filename("tracked", name)
    summary = {"placed": len(done.placed), "total": len(redlines), "remaining": done.remaining,
               "unplaced": [f"{r.act} {r.section}" for r in done.unplaced]}
    return Response(done.content, media_type=DOCX_MEDIA_TYPE,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-LexDiff-Filename": filename,
                             "X-LexDiff-Tracked": json.dumps(summary)})


# ---------- accounts ----------

class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=400)


@app.post("/api/login", dependencies=[Depends(auth.slow_down)])
def login(body: Credentials) -> dict:
    try:
        token, user = auth.sign_in(body.username, body.password)
    except auth.SignInRefused as err:
        raise HTTPException(401, str(err)) from err
    return {"token": token, "user": user}


@app.get("/api/me")
def me(user: auth.User = Depends(auth.signed_in)) -> dict:
    return {"user": user, "usage": usage.summary(user.username, whole_site=user.role == auth.ADMIN)}


# ---------- lawyer review ----------

@app.get("/api/review")
def review(_: auth.User = Depends(auth.need_role(auth.LAWYER, auth.ADMIN))) -> dict:
    return {"records": signoffs.review_list()}


class Decision(BaseModel):
    decision: Literal["approved", "changes", "withdrawn"]
    fingerprint: str = Field(max_length=64)  # of the record as the lawyer saw it
    note: str = Field("", max_length=1000)


@app.post("/api/review/{record_id}")
def review_record(record_id: str, body: Decision, lawyer: auth.User = Depends(auth.need_role(auth.LAWYER))) -> dict:
    """Only a lawyer's own account can sign a record off."""
    if body.decision == "changes" and not body.note.strip():
        raise HTTPException(422, "Say what needs to change")
    try:
        return signoffs.decide(record_id, body.decision, body.fingerprint, body.note, lawyer)
    except KeyError as err:
        raise HTTPException(404, "No such record") from err
    except signoffs.StaleRecord as err:
        raise HTTPException(409, "This record changed after you opened it. Read it again before deciding.") from err


# ---------- case watch ----------

@app.get("/api/watches")
def watches(user: auth.User = Depends(auth.signed_in)) -> dict:
    return {"watches": watch.mine(user.username)}


@app.post("/api/watches", status_code=201)
def add_watch(body: watch.NewWatch, user: auth.User = Depends(auth.signed_in)) -> dict:
    try:
        return watch.add(user.username, body)
    except watch.TooManyWatches as err:
        raise HTTPException(409, f"You can watch up to {watch.MAX_WATCHES} cases. Delete one first.") from err


@app.post("/api/watches/{watch_id}/read")
def read_watch(watch_id: str, user: auth.User = Depends(auth.signed_in)) -> dict:
    if (found := watch.mark_read(user.username, watch_id)) is None:
        raise HTTPException(404, "No such case")
    return found


@app.delete("/api/watches/{watch_id}", status_code=204)
def delete_watch(watch_id: str, user: auth.User = Depends(auth.signed_in)) -> None:
    if not watch.remove(user.username, watch_id):
        raise HTTPException(404, "No such case")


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
