"""Endpoint tests for the qualification & review API."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.api.deps import get_db, get_qualification_trigger
from app.database.models import Qualification, Tender
from app.schemas.qualification import QualificationReport
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


class _FakeQualTrigger:
    """Stand-in for QualificationTrigger: controllable lock + latest report."""

    def __init__(self) -> None:
        self.busy = False
        self.pipeline_ran = False
        self._latest: QualificationReport | None = None

    def start(self) -> str | None:
        return None if self.busy else "2026-08-01T09:00:00+05:30"

    def run_pipeline(self) -> None:
        self.pipeline_ran = True

    def latest(self) -> QualificationReport | None:
        return self._latest


def _seed(session: Session) -> None:
    # One passed AI/ML opportunity and one gated civil-works tender.
    t1 = Tender(
        source="GeM",
        tender_id="G-AI",
        title="PMU for AI/ML platform",
        department="IT",
        organisation="MeitY",
        estimated_value="12 Crore",
        published_date="2026-07-20",
        last_updated="2026-07-20",
        tender_url="https://bidplus.gem.gov.in/bid/G-AI",
        content_hash="h1",
        last_seen="2026-08-01T08:00:00+05:30",
    )
    t2 = Tender(
        source="CPPP",
        tender_id="C-CIVIL",
        title="Road construction",
        department="PWD",
        organisation="State",
        estimated_value="50 Crore",
        published_date="2026-07-18",
        last_updated="2026-07-18",
        tender_url="https://eprocure.gov.in/t/C-CIVIL",
        content_hash="h2",
        last_seen="2026-08-01T08:00:00+05:30",
    )
    session.add_all([t1, t2])
    session.flush()
    session.add_all(
        [
            Qualification(
                tender_id=t1.id,
                opportunity_id="GeM:G-AI",
                tags=["AI/ML", "PMU"],
                value_numeric=120_000_000,
                value_band="10Cr+",
                eligibility_pass=True,
                gate_reason="passed",
                suggested_decision="Pursue",
                strategic_fit_score=85.0,
                financial_score=100.0,
                provisional_score=91.0,
                coverage_pct=50,
                score_breakdown=[],
                model_version="tag:rules-v1/score:provisional-v1",
                qualified_at="2026-08-01T09:00:00+05:30",
            ),
            Qualification(
                tender_id=t2.id,
                opportunity_id="CPPP:C-CIVIL",
                tags=[],
                value_numeric=500_000_000,
                value_band="10Cr+",
                eligibility_pass=False,
                gate_reason="excluded_category",
                suggested_decision="Drop",
                provisional_score=40.0,
                coverage_pct=50,
                score_breakdown=[],
                qualified_at="2026-08-01T09:00:00+05:30",
            ),
        ]
    )
    session.commit()


@pytest.fixture
def fake_trigger() -> _FakeQualTrigger:
    return _FakeQualTrigger()


@pytest.fixture
def client(
    session: Session, fake_trigger: _FakeQualTrigger, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.main import create_app

    _seed(session)
    app = create_app()

    def _override_db() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_qualification_trigger] = lambda: fake_trigger

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    get_settings.cache_clear()


# --- GET /opportunities -------------------------------------------------- #


def test_list_excludes_gated_by_default(client: TestClient) -> None:
    body = client.get("/api/v1/opportunities").json()
    assert body["total"] == 1
    assert body["items"][0]["opportunity_id"] == "GeM:G-AI"


def test_list_can_include_gated(client: TestClient) -> None:
    body = client.get("/api/v1/opportunities", params={"include_gated": True}).json()
    assert body["total"] == 2


def test_filter_by_tag(client: TestClient) -> None:
    assert (
        client.get("/api/v1/opportunities", params={"tag": "AI/ML"}).json()["total"]
        == 1
    )
    assert (
        client.get("/api/v1/opportunities", params={"tag": "Cloud"}).json()["total"]
        == 0
    )


def test_filter_by_min_score(client: TestClient) -> None:
    assert (
        client.get("/api/v1/opportunities", params={"min_score": 95}).json()["total"]
        == 0
    )
    assert (
        client.get("/api/v1/opportunities", params={"min_score": 90}).json()["total"]
        == 1
    )


# --- GET /opportunities/{id} --------------------------------------------- #


def test_get_single_opportunity(client: TestClient) -> None:
    listing = client.get("/api/v1/opportunities").json()
    tid = listing["items"][0]["tender"]["id"]
    resp = client.get(f"/api/v1/opportunities/{tid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["qualification"]["provisional_score"] == 91.0
    assert body["qualification"]["coverage_pct"] == 50
    assert body["qualification"]["qualification_match_score"] is None


def test_missing_opportunity_404(client: TestClient) -> None:
    assert client.get("/api/v1/opportunities/999999").status_code == 404


# --- POST review --------------------------------------------------------- #


def test_submit_review_and_readback(client: TestClient) -> None:
    tid = client.get("/api/v1/opportunities").json()["items"][0]["tender"]["id"]
    resp = client.post(
        f"/api/v1/opportunities/{tid}/review",
        json={
            "decision": "Pursue",
            "reason_codes": ["strategic_client", "large_value"],
            "remarks": "Strong fit.",
            "reviewer": "MS",
        },
    )
    assert resp.status_code == 201
    # Latest review now surfaces on the opportunity.
    opp = client.get(f"/api/v1/opportunities/{tid}").json()
    assert opp["latest_review"]["decision"] == "Pursue"
    assert "large_value" in opp["latest_review"]["reason_codes"]


def test_review_rejects_unknown_reason_code(client: TestClient) -> None:
    tid = client.get("/api/v1/opportunities").json()["items"][0]["tender"]["id"]
    resp = client.post(
        f"/api/v1/opportunities/{tid}/review",
        json={"decision": "Drop", "reason_codes": ["not_a_real_code"]},
    )
    assert resp.status_code == 422


def test_review_on_missing_opportunity_404(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/opportunities/999999/review",
        json={"decision": "Monitor", "reason_codes": []},
    )
    assert resp.status_code == 404


# --- POST /qualify ------------------------------------------------------- #


def test_qualify_starts_run(client: TestClient, fake_trigger: _FakeQualTrigger) -> None:
    resp = client.post("/api/v1/qualify")
    assert resp.status_code == 202
    assert fake_trigger.pipeline_ran is True


def test_qualify_conflict(client: TestClient, fake_trigger: _FakeQualTrigger) -> None:
    fake_trigger.busy = True
    assert client.post("/api/v1/qualify").status_code == 409


def test_qualify_latest_404_then_report(
    client: TestClient, fake_trigger: _FakeQualTrigger
) -> None:
    assert client.get("/api/v1/qualify/latest").status_code == 404
    fake_trigger._latest = QualificationReport(
        run_id="q1", started_at="2026-08-01T09:00:00+05:30", status="completed"
    )
    resp = client.get("/api/v1/qualify/latest")
    assert resp.status_code == 200
    assert resp.json()["run_id"] == "q1"


# --- export -------------------------------------------------------------- #


def test_export_reviews_csv(client: TestClient) -> None:
    tid = client.get("/api/v1/opportunities").json()["items"][0]["tender"]["id"]
    client.post(
        f"/api/v1/opportunities/{tid}/review",
        json={"decision": "Pursue", "reason_codes": ["large_value"], "reviewer": "MS"},
    )
    resp = client.get("/api/v1/export/reviews")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "decision" in resp.text and "Pursue" in resp.text
    # Clean output: deterministic LF terminator, no stray "None" tokens.
    assert "\r" not in resp.text
    assert "None" not in resp.text


def test_export_reviews_json(client: TestClient) -> None:
    tid = client.get("/api/v1/opportunities").json()["items"][0]["tender"]["id"]
    client.post(
        f"/api/v1/opportunities/{tid}/review",
        json={"decision": "Drop", "reason_codes": ["low_value"], "reviewer": "MS"},
    )
    resp = client.get("/api/v1/export/reviews", params={"fmt": "json"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()  # valid JSON array of flat rows
    assert isinstance(body, list) and len(body) == 1
    assert body[0]["decision"] == "Drop"
    assert body[0]["reason_codes"] == "low_value"


# --- GET /portfolio ------------------------------------------------------ #


def test_portfolio_counts_only_qualified(client: TestClient) -> None:
    body = client.get("/api/v1/portfolio").json()
    # Only the gate-passing opportunity is in scope (the civil-works one is out).
    assert body["total_qualified"] == 1
    assert {c["key"]: c["count"] for c in body["by_tag"]} == {"AI/ML": 1, "PMU": 1}
    assert {c["key"]: c["count"] for c in body["by_value_band"]} == {"10Cr+": 1}
    # No human review yet → the pipeline sits in the Unreviewed bucket.
    assert {c["key"]: c["count"] for c in body["by_decision"]} == {"Unreviewed": 1}
    assert body["pipeline_value_pursue"] == 0
    assert body["pursue_count"] == 0


def test_portfolio_pipeline_value_after_pursue(client: TestClient) -> None:
    tid = client.get("/api/v1/opportunities").json()["items"][0]["tender"]["id"]
    client.post(
        f"/api/v1/opportunities/{tid}/review",
        json={"decision": "Pursue", "reason_codes": ["large_value"], "reviewer": "MS"},
    )
    body = client.get("/api/v1/portfolio").json()
    assert body["pursue_count"] == 1
    assert body["pipeline_value_pursue"] == 120_000_000  # the opp's value_numeric
    assert {c["key"]: c["count"] for c in body["by_decision"]} == {"Pursue": 1}


def test_portfolio_counts_upcoming_closings(
    client: TestClient, session: Session
) -> None:
    from datetime import datetime, timedelta, timezone

    ist = timezone(timedelta(hours=5, minutes=30))
    tender = session.query(Tender).filter_by(tender_id="G-AI").one()
    tender.closing_date = (datetime.now(ist) + timedelta(days=10)).isoformat()
    session.commit()

    body = client.get("/api/v1/portfolio", params={"upcoming_days": 30}).json()
    assert body["upcoming_closings"] == 1
    assert body["upcoming_window_days"] == 30
    # A tighter window excludes the same closing date.
    tight = client.get("/api/v1/portfolio", params={"upcoming_days": 5}).json()
    assert tight["upcoming_closings"] == 0
