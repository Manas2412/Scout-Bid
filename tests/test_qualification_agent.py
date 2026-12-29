"""Tests for the QualificationAgent orchestration over stored tenders."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.agents.qualification import QualificationAgent
from app.core.config import Settings
from app.database.models import Qualification, Tender
from app.database.qualification_repository import QualificationRepository
from app.services.eligibility import GateReason
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 8, 1, 9, 0, tzinfo=IST)


def _seed(session: Session) -> None:
    rows = [
        Tender(
            source="GeM",
            tender_id="G-AI",
            title="Selection of PMU for AI/ML Digital Transformation platform",
            department="IT",
            organisation="MeitY",
            estimated_value="12 Crore",
            published_date="2026-07-20",
            last_updated="2026-07-20",
            tender_url="https://bidplus.gem.gov.in/bid/G-AI",
            content_hash="h1",
            last_seen="2026-08-01T08:00:00+05:30",
        ),
        Tender(
            source="CPPP",
            tender_id="C-CIVIL",
            title="Construction of boundary wall and road widening",
            department="PWD",
            organisation="State Govt",
            estimated_value="50 Crore",
            published_date="2026-07-18",
            last_updated="2026-07-18",
            tender_url="https://eprocure.gov.in/t/C-CIVIL",
            content_hash="h2",
            last_seen="2026-08-01T08:00:00+05:30",
        ),
        Tender(
            source="GeM",
            tender_id="G-CLOUD",
            title="Cloud migration and data analytics services",
            department="NIC",
            organisation="MeitY",
            estimated_value="",  # unknown value
            published_date="2026-07-22",
            last_updated="2026-07-22",
            tender_url="https://bidplus.gem.gov.in/bid/G-CLOUD",
            content_hash="h3",
            last_seen="2026-08-01T08:00:00+05:30",
        ),
        Tender(
            source="CPPP",
            tender_id="C-SMALL",
            title="Advisory and consulting services for e-governance",
            department="DIC",
            organisation="MeitY",
            estimated_value="40 Lakh",  # below ₹1 Cr
            published_date="2026-07-19",
            last_updated="2026-07-19",
            tender_url="https://eprocure.gov.in/t/C-SMALL",
            content_hash="h4",
            last_seen="2026-08-01T08:00:00+05:30",
        ),
    ]
    session.add_all(rows)
    session.commit()


def _agent(session: Session) -> QualificationAgent:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    # Ingestion is exercised in test_document_ingest; disable it here so these
    # spine tests stay hermetic (no network for the tenders' tender_url).
    return QualificationAgent(
        Settings(document_ingest_enabled=False),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
    )


def _qual(session: Session, tender_id: str) -> Qualification:
    repo = QualificationRepository(session)
    tender = next(t for t in repo.iter_tenders() if t.tender_id == tender_id)
    qual = repo.get_qualification(tender.id)
    assert qual is not None
    return qual


def test_run_qualifies_every_tender(session: Session) -> None:
    _seed(session)
    report = _agent(session).run(run_id="q1")
    assert report.status == "completed"
    assert report.total_processed == 4
    # G-AI and G-CLOUD pass; C-CIVIL and C-SMALL are gated.
    assert report.total_passed == 2
    assert report.total_gated == 2


def test_high_value_ai_ml_passes_with_score(session: Session) -> None:
    _seed(session)
    _agent(session).run()
    qual = _qual(session, "G-AI")
    assert qual.eligibility_pass is True
    assert qual.gate_reason == GateReason.PASSED.value
    assert "AI/ML" in qual.tags and "PMU" in qual.tags
    assert qual.value_band == "10Cr+"
    assert qual.provisional_score is not None and qual.provisional_score > 80
    assert qual.coverage_pct == 50
    # Deferred parameters are NULL, not 0.
    assert qual.qualification_match_score is None
    assert qual.win_probability_score is None


def test_unknown_value_passes_as_monitor(session: Session) -> None:
    _seed(session)
    _agent(session).run()
    qual = _qual(session, "G-CLOUD")
    assert qual.eligibility_pass is True
    assert qual.gate_reason == GateReason.VALUE_UNCONFIRMED.value
    assert qual.suggested_decision == "Monitor"
    assert qual.value_band == "unknown"
    assert qual.financial_score is None
    assert qual.coverage_pct == 30


def test_civil_works_is_gated(session: Session) -> None:
    _seed(session)
    _agent(session).run()
    qual = _qual(session, "C-CIVIL")
    assert qual.eligibility_pass is False
    assert qual.gate_reason == GateReason.EXCLUDED_CATEGORY.value


def test_below_min_value_is_gated(session: Session) -> None:
    _seed(session)
    _agent(session).run()
    qual = _qual(session, "C-SMALL")
    assert qual.eligibility_pass is False
    assert qual.gate_reason == GateReason.BELOW_MIN_VALUE.value


def test_rerun_is_idempotent(session: Session) -> None:
    _seed(session)
    _agent(session).run()
    _agent(session).run()  # second pass must not duplicate qualification rows
    rows = session.query(Qualification).all()
    assert len(rows) == 4
