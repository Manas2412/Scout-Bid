"""Tests for TenderRepository: lookups, writes, filtering, sorting, paging, counts."""

from __future__ import annotations

from app.database.models import Tender
from app.database.repository import TenderRepository
from sqlalchemy.orm import Session


def _make_row(
    *,
    source: str = "GeM",
    tender_id: str = "GEM1",
    title: str = "Supply of Laptops",
    department: str = "IT",
    published_date: str = "2026-07-20",
    closing_date: str = "2026-08-01",
    status: str = "New",
    last_seen: str = "2026-07-29T08:00:00+05:30",
) -> Tender:
    return Tender(
        source=source,
        tender_id=tender_id,
        title=title,
        department=department,
        organisation="Ministry",
        estimated_value="1000000",
        published_date=published_date,
        closing_date=closing_date,
        last_updated=published_date,
        status=status,
        tender_url="https://example.gov/t/1",
        document_url="",
        content_hash="abc",
        last_seen=last_seen,
    )


def test_add_assigns_primary_key(session: Session) -> None:
    repo = TenderRepository(session)
    row = repo.add(_make_row())
    assert row.id is not None


def test_get_by_source_and_id_roundtrip(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row(source="CPPP", tender_id="C-42"))
    found = repo.get_by_source_and_id("CPPP", "C-42")
    assert found is not None
    assert found.tender_id == "C-42"
    assert repo.get_by_source_and_id("CPPP", "missing") is None


def test_get_by_id(session: Session) -> None:
    repo = TenderRepository(session)
    row = repo.add(_make_row())
    assert repo.get_by_id(row.id) is not None
    assert repo.get_by_id(9999) is None


def test_search_filters_by_title_and_department(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row(tender_id="A", title="Purchase of Servers", department="IT"))
    repo.add(_make_row(tender_id="B", title="Road works", department="PWD"))

    rows, total = repo.list_tenders(q="server")
    assert total == 1 and rows[0].tender_id == "A"

    rows, total = repo.list_tenders(q="pwd")
    assert total == 1 and rows[0].tender_id == "B"


def test_filter_by_source_and_status(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row(source="GeM", tender_id="G1", status="New"))
    repo.add(_make_row(source="CPPP", tender_id="C1", status="Updated"))

    rows, total = repo.list_tenders(source="CPPP")
    assert total == 1 and rows[0].source == "CPPP"

    rows, total = repo.list_tenders(status="Updated")
    assert total == 1 and rows[0].status == "Updated"


def test_sorting_desc_and_asc(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row(tender_id="old", published_date="2026-01-01"))
    repo.add(_make_row(tender_id="new", published_date="2026-12-31"))

    rows, _ = repo.list_tenders(sort="-published_date")
    assert rows[0].tender_id == "new"

    rows, _ = repo.list_tenders(sort="published_date")
    assert rows[0].tender_id == "old"


def test_invalid_sort_falls_back_to_default(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row(tender_id="old", published_date="2026-01-01"))
    repo.add(_make_row(tender_id="new", published_date="2026-12-31"))
    rows, _ = repo.list_tenders(sort="; DROP TABLE tender")
    assert rows[0].tender_id == "new"  # default is -published_date


def test_pagination(session: Session) -> None:
    repo = TenderRepository(session)
    for i in range(30):
        repo.add(
            _make_row(tender_id=f"T{i:02d}", published_date=f"2026-07-{i % 28 + 1:02d}")
        )

    page1, total = repo.list_tenders(page=1, page_size=25)
    page2, _ = repo.list_tenders(page=2, page_size=25)
    assert total == 30
    assert len(page1) == 25 and len(page2) == 5


def test_page_size_capped_at_100(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(_make_row())
    rows, _ = repo.list_tenders(page_size=9999)
    assert len(rows) == 1  # capping does not error


def test_count_helpers(session: Session) -> None:
    repo = TenderRepository(session)
    repo.add(
        _make_row(tender_id="N1", status="New", last_seen="2026-07-29T08:00:00+05:30")
    )
    repo.add(
        _make_row(tender_id="N2", status="New", last_seen="2026-07-28T08:00:00+05:30")
    )
    repo.add(
        _make_row(
            tender_id="U1", status="Updated", last_seen="2026-07-29T09:00:00+05:30"
        )
    )

    assert repo.count_total() == 3
    assert repo.count_by_status_on_day("New", "2026-07-29") == 1
    assert repo.count_by_status_on_day("Updated", "2026-07-29") == 1
    assert repo.count_by_status_on_day("New", "2026-07-28") == 1
