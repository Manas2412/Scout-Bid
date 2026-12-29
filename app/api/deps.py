"""FastAPI dependencies.

Provides request-scoped database sessions/repositories and access to the shared,
app-scoped ``RunTracker`` and ``TriggerService`` (stored on ``app.state`` so a
single lock governs all requests). Tests override these to inject fakes.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.database.qualification_repository import QualificationRepository
from app.database.repository import TenderRepository
from app.database.session import get_session
from app.services.qualification_trigger import QualificationTrigger
from app.services.run_tracker import RunTracker
from app.services.trigger import TriggerService


def get_db() -> Iterator[Session]:
    """Yield a request-scoped database session."""
    yield from get_session()


def get_repository(session: Session = Depends(get_db)) -> TenderRepository:
    """Provide a repository bound to the request session."""
    return TenderRepository(session)


def get_qualification_repository(
    session: Session = Depends(get_db),
) -> QualificationRepository:
    """Provide a qualification repository bound to the request session."""
    return QualificationRepository(session)


def get_qualification_trigger(request: Request) -> QualificationTrigger:
    """Return the app-scoped qualification trigger."""
    return request.app.state.qualification_trigger


def get_run_tracker(request: Request) -> RunTracker:
    """Return the app-scoped run tracker."""
    return request.app.state.run_tracker


def get_trigger_service(request: Request) -> TriggerService:
    """Return the app-scoped trigger service."""
    return request.app.state.trigger_service
