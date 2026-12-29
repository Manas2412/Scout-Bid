"""SQLAlchemy ORM models.

The ``tender`` table backs discovery (Phase 1). Phase 2 adds two *additive*
tables that reference it — ``qualification`` (agent output) and ``review`` (the
human-in-the-loop labelled dataset). The Phase 1 ``tender`` table is unchanged;
qualification hangs downstream of it (see engineering_docs/08_PHASE2_PLAN.md §5).

Uniqueness on ``(source, tender_id)`` means no code path can create a duplicate
tender. Indexes support the dashboard stat queries.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Tender(Base):
    """A discovered tender, normalized to the Standard Tender Schema.

    Columns mirror ``StandardTender`` plus dedup/bookkeeping fields
    (``last_seen``, ``content_hash``) and the surrogate primary key.
    """

    __tablename__ = "tender"
    __table_args__ = (
        UniqueConstraint("source", "tender_id", name="uq_tender_source_tender_id"),
        Index("ix_tender_status", "status"),
        Index("ix_tender_last_updated", "last_updated"),
        Index("ix_tender_source", "source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # --- Standard Tender Schema fields ---
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    tender_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    department: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    organisation: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    estimated_value: Mapped[str] = mapped_column(
        String(128), default="", nullable=False
    )
    published_date: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    closing_date: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    last_updated: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    tender_url: Mapped[str] = mapped_column(String(2048), default="", nullable=False)
    document_url: Mapped[str] = mapped_column(String(2048), default="", nullable=False)

    # --- Deduplication / bookkeeping (not part of connector output) ---
    content_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    last_seen: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"Tender(id={self.id!r}, source={self.source!r}, "
            f"tender_id={self.tender_id!r}, status={self.status!r})"
        )


class TenderDocument(Base):
    """Cached text extracted from a tender's document (Phase 2, Increment 2).

    One row per tender (1:1). Raw PDF text is fetched once and cached so the
    qualification pipeline can re-run without re-downloading. ``extraction_status``
    distinguishes a successful extraction (``ok``) from a tender that has no
    document to fetch (``no_document``) and a fetch/parse error (``failed``) —
    mirroring the connectors' per-source failure isolation. Additive and
    downstream of discovery (see engineering_docs/08_PHASE2_PLAN.md §5.1).
    """

    __tablename__ = "tender_document"
    __table_args__ = (
        UniqueConstraint("tender_id", name="uq_tender_document_tender_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[int] = mapped_column(
        ForeignKey("tender.id", ondelete="CASCADE"), nullable=False
    )
    document_url: Mapped[str] = mapped_column(String(2048), default="", nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # One of: "ok" | "no_document" | "failed".
    extraction_status: Mapped[str] = mapped_column(
        String(16), default="no_document", nullable=False
    )
    char_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fetched_at: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # The tender's ``content_hash`` at fetch time. A successful extraction is
    # reused only while this matches the current tender, so a re-crawl that
    # changes the tender (new document) transparently invalidates the cache
    # (idempotency hardening, Increment 3; see DECISIONS D28).
    source_content_hash: Mapped[str] = mapped_column(
        String(64), default="", nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"TenderDocument(tender_id={self.tender_id!r}, "
            f"status={self.extraction_status!r}, chars={self.char_count!r})"
        )


class Qualification(Base):
    """Qualification-agent output for one tender (1:1, re-computable).

    Kept separate from ``tender`` so discovery stays pure and qualification can be
    re-run (re-score without re-crawl). Deferred scoring parameters are stored as
    ``NULL`` — never ``0`` — so the UI can show them as "Needs EY data"
    (engineering_docs/08_PHASE2_PLAN.md §3, §5.2). Document-dependent fields
    (``emd``, ``location``, ``summary``) are nullable now and populated in
    Increment 2.
    """

    __tablename__ = "qualification"
    __table_args__ = (
        UniqueConstraint("tender_id", name="uq_qualification_tender_id"),
        Index("ix_qualification_provisional_score", "provisional_score"),
        Index("ix_qualification_value_band", "value_band"),
        Index("ix_qualification_eligibility_pass", "eligibility_pass"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[int] = mapped_column(
        ForeignKey("tender.id", ondelete="CASCADE"), nullable=False
    )
    opportunity_id: Mapped[str] = mapped_column(String(160), default="", nullable=False)

    # --- classification / extracted metadata ---
    # ``tags`` is the union (display/filter). ``title_tags`` are authoritative
    # (they clear the gate + drive Strategic Fit); ``body_tags`` are weak,
    # document-derived signals shown as secondary (see DECISIONS D22).
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    title_tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    body_tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    value_numeric: Mapped[int | None] = mapped_column(Integer, nullable=True)
    value_band: Mapped[str] = mapped_column(
        String(16), default="unknown", nullable=False
    )
    # Where ``value_numeric`` came from: listing | document | llm | unknown. Kept
    # so a document-derived value is never mistaken for a published one (D29).
    value_source: Mapped[str] = mapped_column(
        String(16), default="unknown", nullable=False
    )
    emd: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(256), default="", nullable=False)

    # --- eligibility gate ---
    eligibility_pass: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    gate_reason: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    suggested_decision: Mapped[str] = mapped_column(
        String(16), default="", nullable=False
    )

    # --- scoring (NULL == not computable, distinct from a real 0) ---
    strategic_fit_score: Mapped[float | None] = mapped_column(nullable=True)
    financial_score: Mapped[float | None] = mapped_column(nullable=True)
    competition_score: Mapped[float | None] = mapped_column(nullable=True)
    qualification_match_score: Mapped[float | None] = mapped_column(nullable=True)
    win_probability_score: Mapped[float | None] = mapped_column(nullable=True)
    provisional_score: Mapped[float | None] = mapped_column(nullable=True)
    coverage_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score_breakdown: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    # --- LLM (Increment 2) ---
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Cached LLM enrichment (signature + tags/barriers/summary) so a re-run does
    # not re-call the LLM unless the prompt version or content changed (D24).
    llm_cache: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # --- bookkeeping ---
    model_version: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qualified_at: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # The tender's ``content_hash`` at qualify time. Re-running the agent skips a
    # tender whose ``content_hash`` and ``model_version`` are both unchanged, so a
    # re-qualify is idempotent and only unchanged work is skipped (Increment 3;
    # see DECISIONS D28).
    source_content_hash: Mapped[str] = mapped_column(
        String(64), default="", nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"Qualification(tender_id={self.tender_id!r}, "
            f"score={self.provisional_score!r}, pass={self.eligibility_pass!r})"
        )


class Review(Base):
    """A human decision on an opportunity — the labelled dataset.

    Multiple reviews per tender are allowed (a decision history); the latest by
    ``reviewed_at`` is authoritative. A snapshot of the qualification at review
    time is stored so a later re-score never rewrites the historical label
    (engineering_docs/08_PHASE2_PLAN.md §5.3, §11).
    """

    __tablename__ = "review"
    __table_args__ = (Index("ix_review_tender_id", "tender_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[int] = mapped_column(
        ForeignKey("tender.id", ondelete="CASCADE"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_codes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    remarks: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reviewer: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    reviewed_at: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    qualification_snapshot: Mapped[dict] = mapped_column(
        JSON, default=dict, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Review(tender_id={self.tender_id!r}, decision={self.decision!r})"
