"""Trigger service — the single entrypoint that starts a discovery run.

Phase 1 has no scheduler: runs start manually (UI button / ``POST /refresh``).
This service is the seam a future scheduler (EventBridge/cron) would call — it
would invoke the exact same ``start()`` / ``run_pipeline()`` pair, so nothing in
the agent or connectors would change.

``start()`` acquires the single-run lock and records a "running" report so
concurrent triggers get rejected; ``run_pipeline()`` executes the pipeline and
always releases the lock.

The pipeline runs in a **separate process** (via ``app.cli``): Playwright's sync
API must launch its browser from a process main thread, which the server's
background-task thread is not (on Windows that raises ``NotImplementedError``).
The subprocess writes its ``RunReport`` to a temp file that this service reads.
A custom ``runner`` can be injected for tests to avoid spawning a process.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.tender import RunReport
from app.services.run_tracker import RunTracker

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

Runner = Callable[[str], RunReport]

# app/services/trigger.py -> parents[2] is the project root (where `app/` lives).
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SUBPROCESS_TIMEOUT_SECONDS = 600


class TriggerService:
    """Starts and executes discovery runs under the single-run lock."""

    def __init__(
        self,
        settings: Settings,
        run_tracker: RunTracker,
        *,
        runner: Runner | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._tracker = run_tracker
        self._runner = runner or self._run_in_subprocess
        self._clock = clock or (lambda: datetime.now(IST))

    def start(self) -> str | None:
        """Reserve a run and return its id, or ``None`` if one is in progress."""
        if not self._tracker.try_acquire():
            logger.warning("refresh rejected: run already in progress")
            return None
        run_id = self._clock().isoformat()
        self._tracker.set_latest(
            RunReport(run_id=run_id, started_at=run_id, status="running", sources=[])
        )
        logger.info("run reserved", extra={"run_id": run_id})
        return run_id

    def run_pipeline(self) -> RunReport:
        """Run discovery (out-of-process) and store its report; release the lock.

        Intended to run in a background task after a successful ``start()``.
        """
        running = self._tracker.latest()
        run_id = running.run_id if running else self._clock().isoformat()
        try:
            report = self._runner(run_id)
            self._tracker.set_latest(report)
            return report
        finally:
            self._tracker.release()

    def _run_in_subprocess(self, run_id: str) -> RunReport:
        """Run the discovery CLI in a separate process and read its report."""
        fd, out_name = tempfile.mkstemp(suffix=".json", prefix="run_")
        os.close(fd)
        out_path = Path(out_name)
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.cli",
                    "discover",
                    "--run-id",
                    run_id,
                    "--out",
                    str(out_path),
                ],
                cwd=str(_PROJECT_ROOT),
                capture_output=True,
                text=True,
                timeout=_SUBPROCESS_TIMEOUT_SECONDS,
            )
            data = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
            if data.strip():
                return RunReport.model_validate_json(data)
            logger.error(
                "discovery subprocess produced no report",
                extra={"returncode": proc.returncode, "stderr": proc.stderr[-800:]},
            )
        except Exception as exc:  # noqa: BLE001 - report failure, never crash
            logger.error("discovery subprocess failed", extra={"error": str(exc)})
        finally:
            out_path.unlink(missing_ok=True)
        now = self._clock().isoformat()
        return RunReport(
            run_id=run_id, started_at=run_id, finished_at=now, status="failed"
        )
