"""In-memory run tracking and single-run lock.

Phase 1 runs entirely in-process with a manual trigger, so run state lives in
memory. ``RunTracker`` guarantees at most one discovery run at a time (backing
the API's ``409`` response) and holds the latest ``RunReport`` for
``GET /runs/latest`` and the ``last_run_at`` stat. It is thread-safe because the
pipeline executes in FastAPI's background threadpool.
"""

from __future__ import annotations

import threading

from app.schemas.tender import RunReport


class RunTracker:
    """Thread-safe holder of run-in-progress state and the latest report."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = False
        self._latest: RunReport | None = None

    def try_acquire(self) -> bool:
        """Mark a run as started if none is running. Return whether acquired."""
        with self._lock:
            if self._running:
                return False
            self._running = True
            return True

    def release(self) -> None:
        """Mark the current run as finished."""
        with self._lock:
            self._running = False

    def is_running(self) -> bool:
        """Return whether a run is currently in progress."""
        with self._lock:
            return self._running

    def set_latest(self, report: RunReport) -> None:
        """Store the most recent run report."""
        with self._lock:
            self._latest = report

    def latest(self) -> RunReport | None:
        """Return the most recent run report, if any."""
        with self._lock:
            return self._latest

    def last_run_at(self) -> str | None:
        """Return the finished (or started) timestamp of the latest run."""
        with self._lock:
            if self._latest is None:
                return None
            return self._latest.finished_at or self._latest.started_at
