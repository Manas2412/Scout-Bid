"""Endpoint tests for the FastAPI layer, using an in-memory DB and fakes."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from app.api.deps import get_db, get_trigger_service
from app.database.models import Tender
from app.schemas.tender import RunReport, SourceRunStat
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date().isoformat()


class _FakeTrigger:
    """Stand-in for TriggerService: no real pipeline, controllable lock."""

    def __init__(self) -> None:
        self.busy = False
        self.pipeline_ran = False

    def start(self) -> str | None:
        return None if self.busy else "2026-07-29T09:15:00+05:30"

    def run_pipeline(self) -> None:
        self.pipeline_ran = True


def _seed(session: Session) -> None:
    rows = [
        Tender(
            source="GeM",
            tender_id="G1",
            title="Supply of Laptops",
            department="IT",
            organisation="Ministry of Education",
            estimated_value="1000000",
            published_date="2026-07-20",
            closing_date="2026-08-01",
            last_updated="2026-07-20",
            status="New",
            tender_url="https://bidplus.gem.gov.in/bid/G1",
            content_hash="h1",
            last_seen=f"{TODAY}T08:00:00+05:30",
        ),
        Tender(
            source="CPPP",
            tender_id="C1",
            title="Road Construction",
            department="PWD",
            organisation="Ministry of Road Transport",
            estimated_value="5000000",
            published_date="2026-07-18",
            closing_date="2026-07-30",
            last_updated="2026-07-25",
            status="Updated",
            tender_url="https://eprocure.gov.in/t/C1",
            content_hash="h2",
            last_seen=f"{TODAY}T08:00:00+05:30",
        ),
    ]
    session.add_all(rows)
    session.commit()


@pytest.fixture
def fake_trigger() -> _FakeTrigger:
    return _FakeTrigger()


@pytest.fixture
def client(
    session: Session, fake_trigger: _FakeTrigger, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    # Keep startup's init_db off the developer's real database file.
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    _seed(session)
    app = create_app()

    def _override_db() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_trigger_service] = lambda: fake_trigger

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    get_settings.cache_clear()


# --- GET /tenders -------------------------------------------------------- #


def test_list_tenders_returns_all(client: TestClient) -> None:
    resp = client.get("/api/v1/tenders")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["page"] == 1 and body["page_size"] == 25
    assert {item["source"] for item in body["items"]} == {"GeM", "CPPP"}


def test_list_tenders_search(client: TestClient) -> None:
    resp = client.get("/api/v1/tenders", params={"q": "laptop"})
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["tender_id"] == "G1"


def test_list_tenders_filter_by_source_and_status(client: TestClient) -> None:
    assert client.get("/api/v1/tenders", params={"source": "CPPP"}).json()["total"] == 1
    assert client.get("/api/v1/tenders", params={"status": "New"}).json()["total"] == 1


def test_list_tenders_page_size_validation(client: TestClient) -> None:
    # page_size over the max is rejected by the query constraint.
    assert client.get("/api/v1/tenders", params={"page_size": 500}).status_code == 422


# --- GET /tenders/{id} --------------------------------------------------- #


def test_get_tender_by_id(client: TestClient) -> None:
    listing = client.get("/api/v1/tenders").json()
    tid = listing["items"][0]["id"]
    resp = client.get(f"/api/v1/tenders/{tid}")
    assert resp.status_code == 200
    assert resp.json()["id"] == tid


def test_get_missing_tender_returns_404(client: TestClient) -> None:
    assert client.get("/api/v1/tenders/999999").status_code == 404


# --- GET /stats ---------------------------------------------------------- #


def test_stats(client: TestClient) -> None:
    body = client.get("/api/v1/stats").json()
    assert body["total_tenders"] == 2
    assert body["new_today"] == 1
    assert body["updated_today"] == 1


# --- POST /refresh ------------------------------------------------------- #


def test_refresh_starts_run(client: TestClient, fake_trigger: _FakeTrigger) -> None:
    resp = client.post("/api/v1/refresh")
    assert resp.status_code == 202
    assert resp.json()["status"] == "started"
    assert fake_trigger.pipeline_ran is True  # background task executed


def test_refresh_conflict_when_running(
    client: TestClient, fake_trigger: _FakeTrigger
) -> None:
    fake_trigger.busy = True
    resp = client.post("/api/v1/refresh")
    assert resp.status_code == 409


# --- GET /runs/latest ---------------------------------------------------- #


def test_latest_run_404_when_none(client: TestClient) -> None:
    assert client.get("/api/v1/runs/latest").status_code == 404


def test_latest_run_returns_report(client: TestClient) -> None:
    report = RunReport(
        run_id="r1",
        started_at="2026-07-29T08:00:00+05:30",
        finished_at="2026-07-29T08:01:00+05:30",
        status="completed",
        sources=[SourceRunStat(source="GeM", discovered=2, new=2)],
    )
    client.app.state.run_tracker.set_latest(report)
    resp = client.get("/api/v1/runs/latest")
    assert resp.status_code == 200
    assert resp.json()["run_id"] == "r1"
    assert resp.json()["sources"][0]["source"] == "GeM"


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
