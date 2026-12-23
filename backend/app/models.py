"""Pydantic models shared by the API, the pipeline and Gemini structured output."""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import BaseModel, Field, field_validator


def _as_list(value):
    """Gemini sometimes returns a single string where a list is expected; accept it as a one-item list."""
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(";") if v.strip()] or [value]
    return value


class Status(str, Enum):
    VALID = "Valid"
    RENUMBERED = "Renumbered"
    CHANGED = "Changed"
    REPEALED = "Repealed / no equivalent"
    STRUCK_DOWN = "Struck down"
    NOT_IN_FORCE = "Not in force"
    OLD_LAW_APPLIES = "Old law still applies"
    NEEDS_REVIEW = "Needs review"


# ---------- Gemini structured-output schema (extraction) ----------

class ExtractedCitation(BaseModel):
    act: str = Field(description="Act exactly as cited, e.g. 'Indian Penal Code, 1860' or 'CrPC'")
    section: str = Field(description="Section/article/rule as cited, e.g. '420', '41A', 'Article 226'")
    context: str = Field(description="The sentence in the document where it is cited")
    offence_date: date | None = Field(None, description="Only if the document has several incidents and ties this section to some of "
                                                        "them: the earliest date of those incidents. Otherwise null")
    offence_end_date: date | None = Field(None, description="The latest of those dates if there is more than one; otherwise null")


class ExtractedCase(BaseModel):
    document_type: str | None = Field(None, description="e.g. anticipatory bail application, quashing petition, writ petition")
    court: str | None = None
    state: str | None = Field(None, description="Indian state of the court/police station, e.g. Maharashtra")
    offence_date: date | None = Field(None, description="Date of the alleged offence/event (earliest, if a range or several)")
    offence_end_date: date | None = Field(None, description="Latest offence date, if a range or several; null for a single day")
    fir_date: date | None = Field(None, description="Date the FIR was registered, if any")
    filing_date: date | None = Field(None, description="Date this document/application was filed or signed")
    case_stage: str | None = Field(None, description="e.g. pre-arrest, investigation, trial, appeal, writ")
    citations: list[ExtractedCitation] = Field(default_factory=list)


# ---------- Engine output ----------

class Assessment(BaseModel):
    act: str
    section: str
    status: Status
    reason: str
    confidence: float = Field(ge=0, le=1)
    new_act: str | None = None
    new_section: str | None = None
    key_delta: str | None = None
    sources: list[str] = Field(default_factory=list)
    binding_note: str | None = None
    court_label: str | None = Field(None, description="Struck down | Stayed | Read down: what a court did to this section")
    court_note: str | None = Field(None, description="The ruling, its weight here, and whether it is lawyer-verified")
    state_note: str | None = Field(None, description="How the case's state has changed this section for itself")
    benefit_note: str | None = Field(None, description="Set when the newer law may be lighter for the accused")
    offence_date: date | None = Field(None, description="Set when the document ties this charge to its own incident")
    offence_end_date: date | None = None


class Redline(BaseModel):
    act: str
    section: str
    original_text: str
    suggested_text: str
    explanation: str
    sources: list[str] = Field(default_factory=list)
    verified: bool = False
    verification_note: str | None = None

    _sources_list = field_validator("sources", mode="before")(_as_list)


class TraceStep(BaseModel):
    """One step of the live Pipeline Trace shown to the user (and reviewers) in the UI."""
    step: str
    detail: str = ""
    model: str | None = Field(None, description="Gemini model ID that answered, or None for deterministic steps")
    tool_calls: list[str] = Field(default_factory=list, description="Function calls Gemini made, e.g. lookup_section(IPC, 420)")
    source: str | None = Field(None, description="Data source used: bigquery / csv / cache")
    status: str = Field("ok", description="ok | fallback | flagged | failed")
    latency_ms: int = 0
    tokens_in: int | None = Field(None, description="Gemini prompt tokens (last call of the step), for cost tracking")
    tokens_out: int | None = Field(None, description="Gemini output tokens incl. thinking (last call of the step)")


# ---------- Precedent Impact (higher-court judgments) ----------

class AuthorityStatus(BaseModel):
    """A court decision and how much weight it carries for the case's forum."""
    case_title: str
    court: str
    date: date
    citation: str | None = None
    binding_status: str = Field(description="BINDING_ART_141 | BINDING_HC | PERSUASIVE_ONLY")
    note: str
    source_url: str | None = None


class JudgmentRef(BaseModel):
    id: str
    case_title: str
    court: str
    decision_date: date
    case_number: str | None = None
    citation: str | None = None
    bench: str | None = None
    binding_scope: str | None = None
    holding_summary: str | None = None
    source_url: str | None = None


class PrecedentMatch(BaseModel):
    """Deterministic result: a binding higher-court order the document does not yet reflect."""
    judgment_id: str
    case_title: str
    case_number: str | None = None
    court: str
    decision_date: date
    binding_status: str = Field(description="BINDING_ART_141 | BINDING_HC | PERSUASIVE_ONLY")
    binding_note: str
    reasons: list[str] = Field(default_factory=list)
    source_url: str | None = None
    relied_on_authorities: list[AuthorityStatus] = Field(default_factory=list)
    subsequent_hc_confirmation: JudgmentRef | None = None


class DocumentUpdate(BaseModel):
    title: str = ""
    original_text: str = ""
    suggested_text: str
    explanation: str = ""
    authorities: list[str] = Field(default_factory=list)
    verified: bool = False
    verification_note: str | None = None

    _authorities_list = field_validator("authorities", mode="before")(_as_list)


class HearingArgument(BaseModel):
    point_title: str
    argument_script: str
    anticipated_objection: str
    rebuttal: str
    authority_cited: str
    verified: bool = False

    @field_validator("authority_cited", mode="before")
    @classmethod
    def _join_authorities(cls, value):
        return "; ".join(value) if isinstance(value, list) else value
    verification_note: str | None = None


class PrecedentBriefDraft(BaseModel):
    """What Gemini (or the deterministic fallback) writes; verified fields are set by the verifier."""
    why_it_impacts_case: str
    binding_hierarchy_note: str
    document_updates: list[DocumentUpdate]
    next_hearing_arguments: list[HearingArgument]


class PrecedentImpact(BaseModel):
    match: PrecedentMatch
    why_it_impacts_case: str
    binding_hierarchy_note: str
    document_updates: list[DocumentUpdate]
    next_hearing_arguments: list[HearingArgument]
    subsequent_hc_outcome: JudgmentRef | None = None
    assessments: list[Assessment] = Field(default_factory=list)
    audit_trace: list[TraceStep] = Field(default_factory=list)
    total_latency_ms: int = 0
    cached: bool = False


class AuthorityCheck(BaseModel):
    """A judgment that a later court has overruled, stayed or changed."""
    id: str
    case_title: str
    citation: str | None = None
    court: str
    effect: str = Field(description="What the later court did, e.g. Overruled, Held incorrect, Per incuriam, Recalled, Modified, Stayed")
    point: str
    by_title: str
    by_citation: str | None = None
    by_court: str
    by_date: date
    source_url: str | None = None
    source_is_quote: bool = Field(False, description="source_url is a still later judgment that quotes the ruling")
    weight: str = Field(description="How far the later ruling binds the courts of the case's state")
    name_only: bool = Field(False, description="Matched by name, not by citation: it could be a different case")
    decided_after_document: bool = False
    later_case_cited: bool = Field(False, description="The document also cites the later ruling, so it may already deal with this")
    verified: bool = False


class AuthorityReport(BaseModel):
    warnings: list[AuthorityCheck] = Field(default_factory=list)
    unchecked: list[str] = Field(default_factory=list, description="Reported citations with no record here: not a sign they are good law")
    records: int = Field(0, description="How many overruled, stayed or changed judgments LexDiff knows")


class AnalysisResult(BaseModel):
    case: ExtractedCase
    assessments: list[Assessment]
    redlines: list[Redline]
    model_trace: list[str] = Field(default_factory=list, description="Which model/step produced what, for the How-it-works view")
    audit_trace: list[TraceStep] = Field(default_factory=list, description="Structured per-step trace: model, tool calls, source, latency")
    total_latency_ms: int = 0
    warnings: list[str] = Field(default_factory=list, description="Plain-language problems for the lawyer, e.g. no citations found")
    review_previews: list[Redline] = Field(
        default_factory=list,
        description="For Needs-review citations: deterministic wording IF the court applies the new code. "
                    "A preview for the lawyer's decision, never an automatic change")
    precedent_alerts: list[PrecedentMatch] = Field(
        default_factory=list, description="Binding higher-court orders the document does not yet reflect (deterministic)")
    authorities: AuthorityReport = Field(default_factory=AuthorityReport, description="Are the cited judgments still good law?")
    cached: bool = False
