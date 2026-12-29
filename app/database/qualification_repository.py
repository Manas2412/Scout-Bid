"""Data access for qualification and review (Phase 2).

Kept separate from ``TenderRepository`` so discovery persistence stays focused.
Like the Phase 1 repository, this is the only place qualification/review queries
live, it never commits (the caller owns the transaction), and every query goes
through here so a later PostgreSQL swap is localized.

Tag and decision filtering is applied in Python after a DB-level pre-filter
(eligibility / value band / min score / source): at POC scale this is simpler and
more portable than JSON-column predicates, and it is explicitly bounded by the
pre-filter. If volume grows, these move into indexed columns — see
engineering_docs/08_PHASE2_PLAN.md §5.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Qualification, Review, Tender, TenderDocument

_SORTABLE = {
    "provisional_score": Qualification.provisional_score,
    "value_numeric": Qualification.value_numeric,
    "qualified_at": Qualification.qualified_at,
}
_DEFAULT_SORT = "-provisional_score"


class QualificationRepository:
    """Persistence and queries for qualifications and reviews."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # --- tenders to qualify ---------------------------------------------- #

    def iter_tenders(self) -> list[Tender]:
        """Return all stored tenders (qualification is re-computable over all)."""
        return list(self._session.scalars(select(Tender)).all())

    # --- tender documents (cached extraction) ---------------------------- #

    def get_tender_document(self, tender_pk: int) -> TenderDocument | None:
        stmt = select(TenderDocument).where(TenderDocument.tender_id == tender_pk)
        return self._session.scalars(stmt).one_or_none()

    def upsert_tender_document(
        self, tender_pk: int, **fields: object
    ) -> TenderDocument:
        """Insert or update the cached document row for a tender."""
        row = self.get_tender_document(tender_pk)
        if row is None:
            row = TenderDocument(tender_id=tender_pk)
            self._session.add(row)
        for key, value in fields.items():
            setattr(row, key, value)
        self._session.flush()
        return row

    # --- qualification writes -------------------------------------------- #

    def get_qualification(self, tender_pk: int) -> Qualification | None:
        stmt = select(Qualification).where(Qualification.tender_id == tender_pk)
        return self._session.scalars(stmt).one_or_none()

    def upsert_qualification(self, tender_pk: int, **fields: object) -> Qualification:
        """Insert or update the qualification row for a tender."""
        row = self.get_qualification(tender_pk)
        if row is None:
            row = Qualification(tender_id=tender_pk)
            self._session.add(row)
        for key, value in fields.items():
            setattr(row, key, value)
        self._session.flush()
        return row

    # --- reviews ---------------------------------------------------------- #

    def add_review(self, tender_pk: int, **fields: object) -> Review:
        row = Review(tender_id=tender_pk, **fields)
        self._session.add(row)
        self._session.flush()
        return row

    def latest_review(self, tender_pk: int) -> Review | None:
        stmt = (
            select(Review)
            .where(Review.tender_id == tender_pk)
            .order_by(Review.reviewed_at.desc(), Review.id.desc())
            .limit(1)
        )
        return self._session.scalars(stmt).one_or_none()

    def all_reviews(self) -> list[Review]:
        stmt = select(Review).order_by(Review.reviewed_at.asc(), Review.id.asc())
        return list(self._session.scalars(stmt).all())

    # --- opportunity queries --------------------------------------------- #

    def get_opportunity(self, tender_pk: int) -> tuple[Tender, Qualification] | None:
        """Return (tender, qualification) for one tender, or ``None``."""
        tender = self._session.get(Tender, tender_pk)
        if tender is None:
            return None
        qual = self.get_qualification(tender_pk)
        if qual is None:
            return None
        return tender, qual

    def list_opportunities(
        self,
        *,
        source: str | None = None,
        value_band: str | None = None,
        min_score: float | None = None,
        eligibility: bool | None = True,
        tag: str | None = None,
        decision: str | None = None,
        sort: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[tuple[Tender, Qualification, Review | None]], int]:
        """Return a page of qualified opportunities and the total count.

        ``eligibility`` defaults to ``True`` (only tenders that passed the gate);
        pass ``None`` to include gated ones. ``tag`` and ``decision`` are matched
        in Python over the DB pre-filtered set.
        """
        stmt = select(Tender, Qualification).join(
            Qualification, Qualification.tender_id == Tender.id
        )
        if source:
            stmt = stmt.where(Tender.source == source)
        if value_band:
            stmt = stmt.where(Qualification.value_band == value_band)
        if eligibility is not None:
            stmt = stmt.where(Qualification.eligibility_pass.is_(eligibility))
        if min_score is not None:
            stmt = stmt.where(Qualification.provisional_score >= min_score)

        rows = list(self._session.execute(stmt).all())

        # Attach latest review; apply tag/decision filters in Python.
        enriched: list[tuple[Tender, Qualification, Review | None]] = []
        for tender, qual in rows:
            review = self.latest_review(tender.id)
            if tag and tag not in (qual.tags or []):
                continue
            if decision and (review is None or review.decision != decision):
                continue
            enriched.append((tender, qual, review))

        enriched.sort(key=_sort_key(sort))
        total = len(enriched)
        page = max(page, 1)
        page_size = max(1, min(page_size, 100))
        start = (page - 1) * page_size
        return enriched[start : start + page_size], total

    # --- portfolio summary ----------------------------------------------- #

    def portfolio_summary(
        self, *, now_iso: str, upcoming_days: int = 30
    ) -> PortfolioAggregate:
        """Aggregate the qualified pipeline for the executive view.

        Scope is the gate-passing set only (the actual opportunity pipeline).
        Returns counts by tag, value band, and latest-review decision, plus the
        ``Pursue`` pipeline value and a count of opportunities closing within
        ``upcoming_days`` of ``now_iso``. Deferred/absent values never fabricate
        a number: a missing ``value_numeric`` contributes 0 to pipeline value,
        and an unparseable/absent closing date is simply not counted as upcoming.
        """
        stmt = (
            select(Tender, Qualification)
            .join(Qualification, Qualification.tender_id == Tender.id)
            .where(Qualification.eligibility_pass.is_(True))
        )
        rows = list(self._session.execute(stmt).all())

        agg = PortfolioAggregate(total_qualified=len(rows))
        now = _parse_iso(now_iso)
        for tender, qual in rows:
            for tag in qual.tags or []:
                agg.by_tag[tag] = agg.by_tag.get(tag, 0) + 1
            band = qual.value_band or "unknown"
            agg.by_value_band[band] = agg.by_value_band.get(band, 0) + 1

            review = self.latest_review(tender.id)
            decision = review.decision if review is not None else _UNREVIEWED
            agg.by_decision[decision] = agg.by_decision.get(decision, 0) + 1
            if decision == "Pursue":
                agg.pursue_count += 1
                agg.pipeline_value_pursue += qual.value_numeric or 0

            if now is not None and _closes_within(
                tender.closing_date, now, upcoming_days
            ):
                agg.upcoming_closings += 1
        return agg


@dataclass
class PortfolioAggregate:
    """Aggregated portfolio figures over the *qualified* (gate-passing) pipeline.

    Computed in Python over the pre-filtered eligible set (POC scale, consistent
    with ``list_opportunities``). Counts are unordered dicts; the API layer sorts
    and shapes them into the response contract.
    """

    total_qualified: int = 0
    pursue_count: int = 0
    pipeline_value_pursue: int = 0
    upcoming_closings: int = 0
    by_tag: dict[str, int] = field(default_factory=dict)
    by_value_band: dict[str, int] = field(default_factory=dict)
    by_decision: dict[str, int] = field(default_factory=dict)


_UNREVIEWED = "Unreviewed"


def _sort_key(sort: str | None):
    """Return a sort key function for the opportunity list (Nones last)."""
    key = sort or _DEFAULT_SORT
    descending = key.startswith("-")
    name = key.lstrip("-")
    if name not in _SORTABLE:
        name, descending = "provisional_score", True

    def keyfn(item: tuple[Tender, Qualification, Review | None]):
        qual = item[1]
        value = getattr(qual, name, None)
        # None sorts last regardless of direction.
        missing = value is None
        sortable = value if value is not None else 0
        return (missing, -sortable if descending else sortable)

    return keyfn


def _parse_iso(value: str | None):
    """Parse an ISO-8601 timestamp/date to a datetime, or ``None`` if invalid."""
    from datetime import datetime

    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        # Tolerate a bare date (YYYY-MM-DD) or trailing 'Z'.
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None


def _closes_within(closing_date: str | None, now, days: int) -> bool:
    """True if ``closing_date`` is within ``[now, now + days]`` (tz-safe)."""
    from datetime import timedelta

    closing = _parse_iso(closing_date)
    if closing is None:
        return False
    # Align tz-awareness so naive fixtures and aware portal timestamps compare.
    if (closing.tzinfo is None) != (now.tzinfo is None):
        closing = closing.replace(tzinfo=now.tzinfo)
        if now.tzinfo is None:
            closing = closing.replace(tzinfo=None)
    return now <= closing <= now + timedelta(days=days)


def reviews_to_export_rows(reviews: Iterable[Review]) -> list[dict[str, object]]:
    """Flatten reviews into export rows (the labelled dataset)."""
    rows: list[dict[str, object]] = []
    for r in reviews:
        snap = r.qualification_snapshot or {}
        rows.append(
            {
                "tender_id": r.tender_id,
                "decision": r.decision,
                "reason_codes": ";".join(r.reason_codes or []),
                "remarks": r.remarks,
                "reviewer": r.reviewer,
                "reviewed_at": r.reviewed_at,
                "tags": ";".join(snap.get("tags", []) or []),
                "value_band": snap.get("value_band", ""),
                "provisional_score": snap.get("provisional_score"),
                "coverage_pct": snap.get("coverage_pct"),
            }
        )
    return rows
