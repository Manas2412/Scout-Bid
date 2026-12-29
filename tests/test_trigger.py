"""Tests for RunTracker (single-run lock) and TriggerService."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.config import Settings
from app.schemas.tender import RunReport, SourceRunStat
from app.services.run_tracker import RunTracker
from app.services.trigger import TriggerService

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 7, 29, 8, 0, tzinfo=IST)


def _report(run_id: str = "r1") -> RunReport:
    return RunReport(
        run_id=run_id,
        started_at=run_id,
        finished_at="2026-07-29T08:01:00+05:30",
        status="completed",
        sources=[SourceRunStat(source="GeM", discovered=1, new=1)],
    )


# --- RunTracker ---------------------------------------------------------- #


def test_tracker_acquire_and_release() -> None:
    tracker = RunTracker()
    assert tracker.try_acquire() is True
    assert tracker.is_running() is True
    assert tracker.try_acquire() is False  # second acquire blocked
    tracker.release()
    assert tracker.is_running() is False
    assert tracker.try_acquire() is True  # reusable after release


def test_tracker_latest_and_last_run_at() -> None:
    tracker = RunTracker()
    assert tracker.latest() is None
    assert tracker.last_run_at() is None
    tracker.set_latest(_report())
    assert tracker.latest().run_id == "r1"
    assert tracker.last_run_at() == "2026-07-29T08:01:00+05:30"


# --- TriggerService ------------------------------------------------------ #


def _service(tracker: RunTracker) -> TriggerService:
    settings = Settings()

    # Inject a fake runner so no real subprocess/pipeline is spawned; it echoes
    # the run_id it is given, mirroring the real out-of-process runner.
    def runner(run_id: str) -> RunReport:
        return _report().model_copy(update={"run_id": run_id})

    return TriggerService(settings, tracker, runner=runner, clock=lambda: NOW)


def test_start_reserves_run_and_sets_running_report() -> None:
    tracker = RunTracker()
    svc = _service(tracker)
    run_id = svc.start()
    assert run_id == NOW.isoformat()
    assert tracker.is_running() is True
    assert tracker.latest().status == "running"


def test_second_start_is_rejected_while_running() -> None:
    tracker = RunTracker()
    svc = _service(tracker)
    assert svc.start() is not None
    assert svc.start() is None  # 409 path


def test_run_pipeline_stores_report_and_releases() -> None:
    tracker = RunTracker()
    svc = _service(tracker)
    run_id = svc.start()
    report = svc.run_pipeline()

    assert report.status == "completed"
    assert report.run_id == run_id  # id preserved from start() through the run
    assert tracker.is_running() is False
    assert tracker.latest().status == "completed"

    # a new run can start after completion
    assert svc.start() is not None


def test_run_pipeline_releases_lock_on_error() -> None:
    tracker = RunTracker()
    settings = Settings()

    def boom_runner(run_id: str) -> RunReport:
        raise RuntimeError("boom")

    svc = TriggerService(settings, tracker, runner=boom_runner, clock=lambda: NOW)
    svc.start()
    try:
        svc.run_pipeline()
    except RuntimeError:
        pass
    assert tracker.is_running() is False  # lock released even on failure
