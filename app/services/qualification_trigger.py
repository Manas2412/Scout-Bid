"""Qualification trigger — single entrypoint that starts a qualification run.

Mirrors ``TriggerService`` (Phase 1) but runs **in-process**: qualification is
CPU-only in Increment 1 (no Playwright/subprocess needed). It enforces a
single-run lock (backing the API's ``409``) and holds the latest
``QualificationReport`` for ``GET /qualify/latest``. A future scheduler would call
the same ``start()`` / ``run_pipeline()`` pair. Thread-safe: the pipeline runs in
FastAPI's background threadpool (see engineering_docs/08_PHASE2_PLAN.md §12).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from app.agents.qualification import QualificationAgent
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.qualification import QualificationReport

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

Runner = Callable[[str], QualificationReport]


class QualificationTrigger:
    """Starts and executes qualification runs under a single-run lock."""

    def __init__(
        self,
        settings: Settings,
        *,
        runner: Runner | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._runner = runner or self._run_agent
        self._clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()
        self._running = False
        self._latest: QualificationReport | None = None

    # --- run control ------------------------------------------------------ #

    def start(self) -> str | None:
        """Reserve a run; return its id, or ``None`` if one is in progress."""
        with self._lock:
            if self._running:
                logger.warning("qualify rejected: run already in progress")
                return None
            self._running = True
        run_id = self._clock().isoformat()
        self._set_latest(
            QualificationReport(run_id=run_id, started_at=run_id, status="running")
        )
        logger.info("qualification run reserved", extra={"run_id": run_id})
        return run_id

    def run_pipeline(self) -> QualificationReport:
        """Run qualification and store its report; always release the lock."""
        latest = self.latest()
        run_id = latest.run_id if latest else self._clock().isoformat()
        try:
            report = self._runner(run_id)
            self._set_latest(report)
            return report
        except Exception as exc:  # noqa: BLE001 - report failure, never crash
            logger.error("qualification run failed", extra={"error": str(exc)})
            failed = QualificationReport(
                run_id=run_id,
                started_at=run_id,
                finished_at=self._clock().isoformat(),
                status="failed",
            )
            self._set_latest(failed)
            return failed
        finally:
            with self._lock:
                self._running = False

    def _run_agent(self, run_id: str) -> QualificationReport:
        return QualificationAgent(self._settings).run(run_id=run_id)

    # --- state ------------------------------------------------------------ #

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def _set_latest(self, report: QualificationReport) -> None:
        with self._lock:
            self._latest = report

    def latest(self) -> QualificationReport | None:
        with self._lock:
            return self._latest
