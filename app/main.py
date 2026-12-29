"""FastAPI application factory and entrypoint.

Run locally with::

    uvicorn app.main:app --reload

On startup the SQLite database is created (no migration tooling in Phase 1),
connectors are registered, and the shared RunTracker/TriggerService are attached
to ``app.state``. No authentication, no scheduler — discovery is manual.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.qualification_routes import router as qualification_router
from app.api.routes import router
from app.connectors.registry import load_builtin_connectors
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.database.session import init_db
from app.services.qualification_trigger import QualificationTrigger
from app.services.run_tracker import RunTracker
from app.services.trigger import TriggerService

logger = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    configure_logging()
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        init_db()
        load_builtin_connectors()
        logger.info("application started", extra={"app_name": settings.app_name})
        yield

    app = FastAPI(title="Bid Discovery Agent", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Shared, app-scoped services (single run-lock across all requests).
    run_tracker = RunTracker()
    app.state.settings = settings
    app.state.run_tracker = run_tracker
    app.state.trigger_service = TriggerService(settings, run_tracker)
    app.state.qualification_trigger = QualificationTrigger(settings)

    app.include_router(router)
    app.include_router(qualification_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
