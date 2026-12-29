"""Tender data-access layer.

``TenderRepository`` is the *only* place that talks to the database. It exposes
persistence primitives and query helpers; it contains no deduplication policy
(that lives in the dedup service) and no HTTP concerns. Because every query goes
through here, swapping SQLite for PostgreSQL later touches only this class and
the engine URL.

The repository never commits — the caller owns the transaction boundary (via
``session_scope`` for writes, or a request-scoped session for reads).
"""

from __future__ import annotations

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.database.models import Tender
from app.schemas.tender import StandardTender, TenderRead

# Columns a client is allowed to sort by (whitelist guards against injection).
_SORTABLE_COLUMNS: dict[str, object] = {
    "published_date": Tender.published_date,
    "closing_date": Tender.closing_date,
    "last_updated": Tender.last_updated,
}
_DEFAULT_SORT = "-published_date"


def tender_to_read_model(row: Tender) -> TenderRead:
    """Map an ORM row to the API read model."""
    return TenderRead(
        id=row.id,
        source=row.source,
        tender_id=row.tender_id,
        title=row.title,
        department=row.department,
        organisation=row.organisation,
        estimated_value=row.estimated_value,
        published_date=row.published_date,
        closing_date=row.closing_date,
        last_updated=row.last_updated,
        status=row.status,
        tender_url=row.tender_url,
        document_url=row.document_url,
    )


def apply_standard_fields(row: Tender, tender: StandardTender) -> None:
    """Copy Standard Tender Schema fields from ``tender`` onto an ORM row.

    Does not touch dedup/bookkeeping columns (``status``, ``content_hash``,
    ``last_seen``) — those are managed by the deduplication service.
    """
    row.source = tender.source
    row.tender_id = tender.tender_id
    row.title = tender.title
    row.department = tender.department
    row.organisation = tender.organisation
    row.estimated_value = tender.estimated_value
    row.published_date = tender.published_date
    row.closing_date = tender.closing_date
    row.last_updated = tender.last_updated
    row.tender_url = tender.tender_url
    row.document_url = tender.document_url


class TenderRepository:
    """All tender persistence and queries, scoped to one session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # --- lookups ---------------------------------------------------------- #

    def get_by_source_and_id(self, source: str, tender_id: str) -> Tender | None:
        """Return the tender uniquely identified by ``(source, tender_id)``."""
        stmt = select(Tender).where(
            Tender.source == source, Tender.tender_id == tender_id
        )
        return self._session.scalars(stmt).one_or_none()

    def get_by_id(self, tender_id: int) -> Tender | None:
        """Return a tender by database primary key."""
        return self._session.get(Tender, tender_id)

    # --- writes ----------------------------------------------------------- #

    def add(self, row: Tender) -> Tender:
        """Persist a new row and flush so its primary key is populated."""
        self._session.add(row)
        self._session.flush()
        return row

    def flush(self) -> None:
        """Flush pending changes (updates to tracked rows) to the database."""
        self._session.flush()

    # --- queries ---------------------------------------------------------- #

    def list_tenders(
        self,
        *,
        q: str | None = None,
        source: str | None = None,
        status: str | None = None,
        sort: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[Tender], int]:
        """Return a page of tenders and the total count for the filter."""
        stmt = select(Tender)
        stmt = self._apply_filters(stmt, q=q, source=source, status=status)

        total = self._session.scalar(select(func.count()).select_from(stmt.subquery()))

        stmt = self._apply_sort(stmt, sort)
        page = max(page, 1)
        page_size = max(1, min(page_size, 100))
        stmt = stmt.limit(page_size).offset((page - 1) * page_size)

        rows = list(self._session.scalars(stmt).all())
        return rows, int(total or 0)

    def count_total(self) -> int:
        """Return the total number of stored tenders."""
        return int(self._session.scalar(select(func.count(Tender.id))) or 0)

    def count_by_status_on_day(self, status: str, day_prefix: str) -> int:
        """Count tenders with ``status`` whose ``last_seen`` falls on a day.

        ``day_prefix`` is an ISO date like ``2026-07-29``; matched against the
        start of the stored ``last_seen`` timestamp.
        """
        stmt = (
            select(func.count(Tender.id))
            .where(Tender.status == status)
            .where(Tender.last_seen.like(f"{day_prefix}%"))
        )
        return int(self._session.scalar(stmt) or 0)

    # --- internals -------------------------------------------------------- #

    @staticmethod
    def _apply_filters(
        stmt: Select[tuple[Tender]],
        *,
        q: str | None,
        source: str | None,
        status: str | None,
    ) -> Select[tuple[Tender]]:
        if source:
            stmt = stmt.where(Tender.source == source)
        if status:
            stmt = stmt.where(Tender.status == status)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(Tender.title.ilike(like), Tender.department.ilike(like))
            )
        return stmt

    @staticmethod
    def _apply_sort(
        stmt: Select[tuple[Tender]], sort: str | None
    ) -> Select[tuple[Tender]]:
        key = sort or _DEFAULT_SORT
        descending = key.startswith("-")
        column_name = key.lstrip("-")
        column = _SORTABLE_COLUMNS.get(column_name)
        if column is None:
            column = _SORTABLE_COLUMNS[_DEFAULT_SORT.lstrip("-")]
            descending = True
        return stmt.order_by(column.desc() if descending else column.asc())
