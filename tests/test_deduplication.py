"""Tests for the deduplication engine: insert / update / ignore, hashing, status."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.database.repository import TenderRepository
from app.schemas.tender import StandardTender
from app.services.deduplication import (
    DeduplicationService,
    Disposition,
    compute_content_hash,
)
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))


def _tender(**overrides: str) -> StandardTender:
    base = {
        "source": "GeM",
        "tender_id": "GEM2026001234",
        "title": "Supply of Laptops",
        "department": "IT",
        "organisation": "Ministry",
        "estimated_value": "1000000",
        "published_date": "2026-07-20",
        "closing_date": "2026-08-01",
        "last_updated": "2026-07-20",
        "status": "",
        "tender_url": "https://bidplus.gem.gov.in/bid/1",
        "document_url": "",
    }
    base.update(overrides)
    return StandardTender(**base)


def _service(session: Session, now: datetime) -> DeduplicationService:
    return DeduplicationService(TenderRepository(session), clock=lambda: now)


# --- content hash -------------------------------------------------------- #


def test_hash_ignores_last_updated_and_status() -> None:
    a = _tender(last_updated="2026-07-20", status="")
    b = _tender(last_updated="2026-09-99", status="Updated")
    assert compute_content_hash(a) == compute_content_hash(b)


def test_hash_changes_when_content_changes() -> None:
    a = _tender(title="Supply of Laptops")
    b = _tender(title="Supply of Desktops")
    assert compute_content_hash(a) != compute_content_hash(b)


# --- insert path --------------------------------------------------------- #


def test_first_time_insert_marks_new(session: Session) -> None:
    now = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    svc = _service(session, now)
    assert svc.process(_tender()) is Disposition.INSERTED

    row = TenderRepository(session).get_by_source_and_id("GeM", "GEM2026001234")
    assert row is not None
    assert row.status == "New"
    assert row.last_seen == now.isoformat()
    assert row.content_hash != ""


def test_no_duplicate_row_created(session: Session) -> None:
    now = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    svc = _service(session, now)
    svc.process(_tender())
    svc.process(_tender())  # same tender again
    rows, total = TenderRepository(session).list_tenders()
    assert total == 1 and len(rows) == 1


# --- update path --------------------------------------------------------- #


def test_changed_content_marks_updated(session: Session) -> None:
    day1 = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    _service(session, day1).process(_tender())

    day2 = datetime(2026, 7, 30, 8, 0, tzinfo=IST)
    result = _service(session, day2).process(
        _tender(closing_date="2026-08-15", last_updated="2026-07-30")
    )
    assert result is Disposition.UPDATED

    row = TenderRepository(session).get_by_source_and_id("GeM", "GEM2026001234")
    assert row.status == "Updated"
    assert row.closing_date == "2026-08-15"
    assert row.last_updated == "2026-07-30"
    assert row.last_seen == day2.isoformat()


# --- ignore path --------------------------------------------------------- #


def test_unchanged_same_day_keeps_new_status(session: Session) -> None:
    morning = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    _service(session, morning).process(_tender())

    afternoon = datetime(2026, 7, 29, 15, 0, tzinfo=IST)
    result = _service(session, afternoon).process(_tender())
    assert result is Disposition.UNCHANGED

    row = TenderRepository(session).get_by_source_and_id("GeM", "GEM2026001234")
    assert row.status == "New"  # retained same day
    assert row.last_seen == afternoon.isoformat()  # last_seen still refreshed


def test_unchanged_next_day_demotes_to_existing(session: Session) -> None:
    day1 = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    _service(session, day1).process(_tender())

    day2 = datetime(2026, 7, 30, 8, 0, tzinfo=IST)
    result = _service(session, day2).process(_tender())
    assert result is Disposition.UNCHANGED

    row = TenderRepository(session).get_by_source_and_id("GeM", "GEM2026001234")
    assert row.status == "Existing"
    assert row.last_seen == day2.isoformat()


def test_same_source_different_ids_are_distinct(session: Session) -> None:
    now = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    svc = _service(session, now)
    svc.process(_tender(tender_id="A"))
    svc.process(_tender(tender_id="B"))
    _, total = TenderRepository(session).list_tenders()
    assert total == 2


def test_same_id_different_source_are_distinct(session: Session) -> None:
    now = datetime(2026, 7, 29, 8, 0, tzinfo=IST)
    svc = _service(session, now)
    svc.process(_tender(source="GeM", tender_id="SAME"))
    svc.process(_tender(source="CPPP", tender_id="SAME"))
    _, total = TenderRepository(session).list_tenders()
    assert total == 2
