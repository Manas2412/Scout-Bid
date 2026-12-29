"""FastAPI routes (base path ``/api/v1``).

Routes are intentionally thin: they validate/parse request parameters, call a
service or the repository, and shape the response. All business logic lives in
services (dedup, trigger) and the repository. No authentication in Phase 1.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi import status as http_status

from app.api.deps import get_repository, get_run_tracker, get_trigger_service
from app.database.repository import TenderRepository, tender_to_read_model
from app.schemas.tender import (
    RefreshResponse,
    RunReport,
    StatsResponse,
    TenderListResponse,
    TenderRead,
    TenderStatus,
)
from app.services.run_tracker import RunTracker
from app.services.trigger import TriggerService

router = APIRouter(prefix="/api/v1")

IST = timezone(timedelta(hours=5, minutes=30))


@router.get("/tenders", response_model=TenderListResponse)
def list_tenders(
    q: str | None = Query(default=None, description="Search title/department"),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    sort: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    repo: TenderRepository = Depends(get_repository),
) -> TenderListResponse:
    """List tenders with search, filter, sort, and pagination."""
    rows, total = repo.list_tenders(
        q=q, source=source, status=status, sort=sort, page=page, page_size=page_size
    )
    return TenderListResponse(
        items=[tender_to_read_model(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/tenders/{tender_id}", response_model=TenderRead)
def get_tender(
    tender_id: int, repo: TenderRepository = Depends(get_repository)
) -> TenderRead:
    """Return a single tender by database id."""
    row = repo.get_by_id(tender_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    return tender_to_read_model(row)


@router.get("/stats", response_model=StatsResponse)
def get_stats(
    repo: TenderRepository = Depends(get_repository),
    run_tracker: RunTracker = Depends(get_run_tracker),
) -> StatsResponse:
    """Return dashboard summary cards."""
    today = datetime.now(IST).date().isoformat()
    return StatsResponse(
        total_tenders=repo.count_total(),
        new_today=repo.count_by_status_on_day(TenderStatus.NEW.value, today),
        updated_today=repo.count_by_status_on_day(TenderStatus.UPDATED.value, today),
        last_run_at=run_tracker.last_run_at(),
    )


@router.post("/refresh", response_model=RefreshResponse, status_code=202)
def refresh(
    response: Response,
    background_tasks: BackgroundTasks,
    trigger: TriggerService = Depends(get_trigger_service),
) -> RefreshResponse:
    """Manually trigger a discovery run; returns immediately (runs in background)."""
    run_id = trigger.start()
    if run_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A sync is already running.",
        )
    background_tasks.add_task(trigger.run_pipeline)
    return RefreshResponse(run_id=run_id, status="started")


@router.get("/runs/latest", response_model=RunReport)
def latest_run(run_tracker: RunTracker = Depends(get_run_tracker)) -> RunReport:
    """Return the most recent discovery run report."""
    report = run_tracker.latest()
    if report is None:
        raise HTTPException(status_code=404, detail="No runs yet")
    return report
