"""Discovery Agent — orchestrator only.

Responsibilities: enumerate connectors, run each one's ``discover()``, feed the
resulting tenders to the deduplication engine, and assemble a run report. It
performs no HTML parsing and no AI reasoning.

A connector failure never stops the run: it is caught, logged, recorded in the
report's per-source errors, and the next connector proceeds. This is the seam a
future scheduler (EventBridge/cron) would call — it invokes the same ``run()``.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.connectors.base import BaseConnector
from app.connectors.registry import ConnectorRegistry, load_builtin_connectors
from app.core.config import Settings
from app.core.logging import get_logger
from app.database.repository import TenderRepository
from app.database.session import session_scope
from app.schemas.tender import RunReport, SourceRunStat, StandardTender
from app.services.deduplication import DeduplicationService, Disposition
from app.services.normalizer import NormalizerService

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

SessionScopeFactory = Callable[[], AbstractContextManager[Session]]


class DiscoveryAgent:
    """Coordinates a single discovery run across all connectors."""

    def __init__(
        self,
        settings: Settings,
        *,
        normalizer: NormalizerService | None = None,
        connectors: list[BaseConnector] | None = None,
        clock: Callable[[], datetime] | None = None,
        session_scope_factory: SessionScopeFactory | None = None,
    ) -> None:
        self._settings = settings
        self._normalizer = normalizer or NormalizerService()
        self._connectors = connectors
        self._clock = clock or (lambda: datetime.now(IST))
        self._session_scope = session_scope_factory or session_scope

    def _resolve_connectors(self) -> list[BaseConnector]:
        """Return injected connectors, or build them from the registry."""
        if self._connectors is not None:
            return self._connectors
        load_builtin_connectors()
        return ConnectorRegistry.create_all(self._settings, self._normalizer)

    def run(self, run_id: str | None = None) -> RunReport:
        """Execute discovery for every connector and return the run report.

        ``run_id`` may be supplied by the trigger service so the id returned to
        the caller matches the final report; otherwise it defaults to the start
        timestamp.
        """
        started = self._clock()
        run_id = run_id or started.isoformat()
        logger.info("discovery run started", extra={"run_id": run_id})

        sources: list[SourceRunStat] = []
        connectors = self._resolve_connectors()
        with self._session_scope() as session:
            dedup = DeduplicationService(TenderRepository(session), clock=self._clock)
            for connector in connectors:
                sources.append(self._run_connector(connector, dedup))

        finished = self._clock()
        report = RunReport(
            run_id=run_id,
            started_at=started.isoformat(),
            finished_at=finished.isoformat(),
            duration_seconds=(finished - started).total_seconds(),
            status="completed",
            sources=sources,
        )
        self._log_summary(report)
        return report

    def _run_connector(
        self, connector: BaseConnector, dedup: DeduplicationService
    ) -> SourceRunStat:
        """Run one connector and persist its tenders; isolate any failure."""
        stat = SourceRunStat(source=connector.source)
        try:
            result = connector.discover()
        except Exception as exc:  # noqa: BLE001 - run isolation is intentional
            logger.error(
                "connector failed",
                extra={"source": connector.source, "error": str(exc)},
                exc_info=True,
            )
            stat.failed += 1
            stat.errors.append(str(exc))
            return stat

        stat.discovered = result.discovered
        stat.failed = result.failed
        for tender in result.tenders:
            self._persist(tender, dedup, stat)
        return stat

    @staticmethod
    def _persist(
        tender: StandardTender, dedup: DeduplicationService, stat: SourceRunStat
    ) -> None:
        """Deduplicate/persist one tender, updating the per-source counters."""
        try:
            disposition = dedup.process(tender)
        except SQLAlchemyError as exc:
            stat.failed += 1
            stat.errors.append(str(exc))
            logger.error("persist failed", extra={"error": str(exc)})
            return
        if disposition is Disposition.INSERTED:
            stat.new += 1
        elif disposition is Disposition.UPDATED:
            stat.updated += 1

    def _log_summary(self, report: RunReport) -> None:
        """Emit a single structured record summarizing the run."""
        logger.info(
            "discovery run completed",
            extra={
                "run_id": report.run_id,
                "duration_seconds": report.duration_seconds,
                "discovered": sum(s.discovered for s in report.sources),
                "new": sum(s.new for s in report.sources),
                "updated": sum(s.updated for s in report.sources),
                "failed": sum(s.failed for s in report.sources),
            },
        )
