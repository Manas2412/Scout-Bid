"""Pydantic models for the qualification & review API (Phase 2).

Mirrors ``04_API_CONTRACTS.md`` conventions: typed response models for every
endpoint, no untyped dicts. See engineering_docs/08_PHASE2_PLAN.md §12.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.qualification.taxonomy import ALL_REASON_CODES, Decision
from app.schemas.tender import TenderRead


class ScoreBreakdownItem(BaseModel):
    """One scoring parameter's contribution, as returned to the UI."""

    parameter: str
    weight: float
    raw_score: float | None
    status: str  # computed | insufficient_data | deferred
    rationale: str


class QualificationRead(BaseModel):
    """A tender's qualification result."""

    tags: list[str] = Field(default_factory=list)
    title_tags: list[str] = Field(default_factory=list)
    body_tags: list[str] = Field(default_factory=list)
    value_numeric: int | None = None
    value_band: str = "unknown"
    value_source: str = "unknown"
    emd: str = ""
    location: str = ""
    eligibility_pass: bool = False
    gate_reason: str = ""
    suggested_decision: str = ""
    strategic_fit_score: float | None = None
    financial_score: float | None = None
    competition_score: float | None = None
    qualification_match_score: float | None = None
    win_probability_score: float | None = None
    provisional_score: float | None = None
    coverage_pct: int = 0
    score_breakdown: list[ScoreBreakdownItem] = Field(default_factory=list)
    summary: str = ""
    model_version: str = ""
    qualified_at: str = ""


class ReviewRead(BaseModel):
    """A stored human decision."""

    id: int
    decision: str
    reason_codes: list[str] = Field(default_factory=list)
    remarks: str = ""
    reviewer: str = ""
    reviewed_at: str = ""


class OpportunityRead(BaseModel):
    """A qualified opportunity: tender + qualification + latest review."""

    opportunity_id: str
    tender: TenderRead
    qualification: QualificationRead
    latest_review: ReviewRead | None = None


class OpportunityListResponse(BaseModel):
    """Paginated opportunity list for ``GET /opportunities``."""

    items: list[OpportunityRead]
    total: int
    page: int
    page_size: int


class ReviewCreate(BaseModel):
    """Payload for ``POST /opportunities/{id}/review``."""

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    reason_codes: list[str] = Field(default_factory=list)
    remarks: str = ""
    reviewer: str = ""

    @field_validator("reason_codes")
    @classmethod
    def _known_codes(cls, codes: list[str]) -> list[str]:
        unknown = [c for c in codes if c not in ALL_REASON_CODES]
        if unknown:
            raise ValueError(f"unknown reason codes: {', '.join(unknown)}")
        return codes


class SourceQualStat(BaseModel):
    """Per-source qualification counts within a run."""

    source: str
    processed: int = 0
    passed: int = 0
    gated: int = 0
    failed: int = 0
    skipped: int = 0  # unchanged tender + model → idempotent no-op (D28)
    errors: list[str] = Field(default_factory=list)


class QualificationReport(BaseModel):
    """Report of a qualification run for ``GET /qualify/latest``."""

    run_id: str
    started_at: str
    finished_at: str | None = None
    duration_seconds: float | None = None
    status: str
    total_processed: int = 0
    total_passed: int = 0
    total_gated: int = 0
    total_skipped: int = 0
    sources: list[SourceQualStat] = Field(default_factory=list)


class QualifyResponse(BaseModel):
    """Acknowledgement for ``POST /qualify``."""

    run_id: str
    status: str


class CountItem(BaseModel):
    """One labelled count in a portfolio breakdown (sorted by the API)."""

    key: str
    count: int


class PortfolioSummary(BaseModel):
    """Executive rollup of the qualified pipeline for ``GET /portfolio``.

    Scope is the gate-passing opportunity set. ``pipeline_value_pursue`` sums the
    numeric estimated value of opportunities a reviewer marked ``Pursue`` (rupees;
    missing values contribute 0, never a fabricated figure). Breakdowns are sorted
    by descending count so the UI can render them directly.
    """

    total_qualified: int = 0
    pursue_count: int = 0
    pipeline_value_pursue: int = 0
    upcoming_closings: int = 0
    upcoming_window_days: int = 30
    by_tag: list[CountItem] = Field(default_factory=list)
    by_value_band: list[CountItem] = Field(default_factory=list)
    by_decision: list[CountItem] = Field(default_factory=list)
    generated_at: str = ""
