"""FastAPI routes for qualification & review (Phase 2, base ``/api/v1``).

Thin routes, same contract discipline as Phase 1: parse params, call the
repository/trigger, shape a typed response. Business logic lives in the
qualification services and agent (see engineering_docs/08_PHASE2_PLAN.md §12).
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi import status as http_status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_db,
    get_qualification_repository,
    get_qualification_trigger,
)
from app.database.models import Qualification, Review, Tender
from app.database.qualification_repository import (
    QualificationRepository,
    reviews_to_export_rows,
)
from app.database.repository import tender_to_read_model
from app.schemas.qualification import (
    CountItem,
    OpportunityListResponse,
    OpportunityRead,
    PortfolioSummary,
    QualificationRead,
    QualificationReport,
    QualifyResponse,
    ReviewCreate,
    ReviewRead,
    ScoreBreakdownItem,
)

router = APIRouter(prefix="/api/v1")

IST = timezone(timedelta(hours=5, minutes=30))


# --------------------------------------------------------------------------- #
# mappers
# --------------------------------------------------------------------------- #


def _qualification_to_read(qual: Qualification) -> QualificationRead:
    return QualificationRead(
        tags=list(qual.tags or []),
        title_tags=list(qual.title_tags or []),
        body_tags=list(qual.body_tags or []),
        value_numeric=qual.value_numeric,
        value_band=qual.value_band,
        value_source=qual.value_source,
        emd=qual.emd,
        location=qual.location,
        eligibility_pass=qual.eligibility_pass,
        gate_reason=qual.gate_reason,
        suggested_decision=qual.suggested_decision,
        strategic_fit_score=qual.strategic_fit_score,
        financial_score=qual.financial_score,
        competition_score=qual.competition_score,
        qualification_match_score=qual.qualification_match_score,
        win_probability_score=qual.win_probability_score,
        provisional_score=qual.provisional_score,
        coverage_pct=qual.coverage_pct,
        score_breakdown=[
            ScoreBreakdownItem(**item) for item in (qual.score_breakdown or [])
        ],
        summary=qual.summary,
        model_version=qual.model_version,
        qualified_at=qual.qualified_at,
    )


def _review_to_read(review: Review | None) -> ReviewRead | None:
    if review is None:
        return None
    return ReviewRead(
        id=review.id,
        decision=review.decision,
        reason_codes=list(review.reason_codes or []),
        remarks=review.remarks,
        reviewer=review.reviewer,
        reviewed_at=review.reviewed_at,
    )


def _opportunity_to_read(
    tender: Tender, qual: Qualification, review: Review | None
) -> OpportunityRead:
    return OpportunityRead(
        opportunity_id=qual.opportunity_id or f"{tender.source}:{tender.tender_id}",
        tender=tender_to_read_model(tender),
        qualification=_qualification_to_read(qual),
        latest_review=_review_to_read(review),
    )


# --------------------------------------------------------------------------- #
# run control
# --------------------------------------------------------------------------- #


@router.post("/qualify", response_model=QualifyResponse, status_code=202)
def qualify(
    background_tasks: BackgroundTasks,
    trigger=Depends(get_qualification_trigger),
) -> QualifyResponse:
    """Run the qualification pipeline over stored tenders (runs in background)."""
    run_id = trigger.start()
    if run_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A qualification run is already in progress.",
        )
    background_tasks.add_task(trigger.run_pipeline)
    return QualifyResponse(run_id=run_id, status="started")


@router.get("/qualify/latest", response_model=QualificationReport)
def latest_qualification(
    trigger=Depends(get_qualification_trigger),
) -> QualificationReport:
    """Return the most recent qualification run report."""
    report = trigger.latest()
    if report is None:
        raise HTTPException(status_code=404, detail="No qualification runs yet")
    return report


# --------------------------------------------------------------------------- #
# opportunities
# --------------------------------------------------------------------------- #


@router.get("/opportunities", response_model=OpportunityListResponse)
def list_opportunities(
    source: str | None = Query(default=None),
    value_band: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0, le=100),
    include_gated: bool = Query(default=False, description="Include gated-out tenders"),
    sort: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    repo: QualificationRepository = Depends(get_qualification_repository),
) -> OpportunityListResponse:
    """List qualified opportunities with filter, sort, and pagination."""
    rows, total = repo.list_opportunities(
        source=source,
        value_band=value_band,
        tag=tag,
        decision=decision,
        min_score=min_score,
        eligibility=None if include_gated else True,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return OpportunityListResponse(
        items=[_opportunity_to_read(t, q, r) for t, q, r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/opportunities/{tender_id}", response_model=OpportunityRead)
def get_opportunity(
    tender_id: int,
    repo: QualificationRepository = Depends(get_qualification_repository),
) -> OpportunityRead:
    """Return a single qualified opportunity by tender id."""
    found = repo.get_opportunity(tender_id)
    if found is None:
        raise HTTPException(
            status_code=404, detail="Opportunity not found or not yet qualified"
        )
    tender, qual = found
    return _opportunity_to_read(tender, qual, repo.latest_review(tender_id))


@router.post(
    "/opportunities/{tender_id}/review",
    response_model=ReviewRead,
    status_code=201,
)
def submit_review(
    tender_id: int,
    payload: ReviewCreate,
    repo: QualificationRepository = Depends(get_qualification_repository),
    session: Session = Depends(get_db),
) -> ReviewRead:
    """Record a human decision (the labelled dataset) on an opportunity."""
    found = repo.get_opportunity(tender_id)
    if found is None:
        raise HTTPException(
            status_code=404, detail="Opportunity not found or not yet qualified"
        )
    _tender, qual = found
    snapshot = _qualification_to_read(qual).model_dump()
    review = repo.add_review(
        tender_id,
        decision=payload.decision.value,
        reason_codes=payload.reason_codes,
        remarks=payload.remarks,
        reviewer=payload.reviewer,
        reviewed_at=datetime.now(IST).isoformat(),
        qualification_snapshot=snapshot,
    )
    session.commit()
    return _review_to_read(review)  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# portfolio summary (executive view)
# --------------------------------------------------------------------------- #


def _sorted_counts(counts: dict[str, int]) -> list[CountItem]:
    """Sort a count map by descending count, then key, into response items."""
    return [
        CountItem(key=key, count=count)
        for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


@router.get("/portfolio", response_model=PortfolioSummary)
def portfolio(
    upcoming_days: int = Query(default=30, ge=1, le=365),
    repo: QualificationRepository = Depends(get_qualification_repository),
) -> PortfolioSummary:
    """Executive rollup of the qualified pipeline (counts + Pursue pipeline value)."""
    now = datetime.now(IST)
    agg = repo.portfolio_summary(now_iso=now.isoformat(), upcoming_days=upcoming_days)
    return PortfolioSummary(
        total_qualified=agg.total_qualified,
        pursue_count=agg.pursue_count,
        pipeline_value_pursue=agg.pipeline_value_pursue,
        upcoming_closings=agg.upcoming_closings,
        upcoming_window_days=upcoming_days,
        by_tag=_sorted_counts(agg.by_tag),
        by_value_band=_sorted_counts(agg.by_value_band),
        by_decision=_sorted_counts(agg.by_decision),
        generated_at=now.isoformat(),
    )


# --------------------------------------------------------------------------- #
# labelled-dataset export
# --------------------------------------------------------------------------- #


@router.get("/export/reviews")
def export_reviews(
    fmt: str = Query(default="csv", pattern="^(csv|json)$"),
    repo: QualificationRepository = Depends(get_qualification_repository),
) -> Response:
    """Download the labelled review dataset as CSV (default) or JSON."""
    rows = reviews_to_export_rows(repo.all_reviews())
    if fmt == "json":
        return Response(
            content=json.dumps(rows, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=reviews.json"},
        )
    fieldnames = [
        "tender_id",
        "decision",
        "reason_codes",
        "remarks",
        "reviewer",
        "reviewed_at",
        "tags",
        "value_band",
        "provisional_score",
        "coverage_pct",
    ]
    buffer = io.StringIO(newline="")
    # ``\n`` line terminator (not the csv default ``\r\n``) and ``restval=""`` keep
    # the output deterministic and free of stray "None" tokens; ``extrasaction``
    # guards against a snapshot key drifting into an unexpected column.
    writer = csv.DictWriter(
        buffer,
        fieldnames=fieldnames,
        lineterminator="\n",
        restval="",
        extrasaction="ignore",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=reviews.csv"},
    )
