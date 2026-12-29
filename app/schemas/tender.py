"""The Standard Tender Schema and API response models.

The ``StandardTender`` model is the single, non-negotiable contract every
connector returns (see engineering_docs/05_JSON_SCHEMA.md). No connector may add,
drop, or rename fields. Optional fields default to ``""`` — never ``null``,
never omitted. ``status`` is set by the deduplication engine, not connectors.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Source(str, Enum):
    """Supported portal identifiers."""

    GEM = "GeM"
    CPPP = "CPPP"


class TenderStatus(str, Enum):
    """Lifecycle status assigned by the deduplication engine."""

    NEW = "New"
    UPDATED = "Updated"
    EXISTING = "Existing"


# Fields excluded from the content hash: they describe *when/what happened to*
# the record, not the tender's substance, so they must not affect equality.
HASH_EXCLUDED_FIELDS: frozenset[str] = frozenset({"last_updated", "status"})


class StandardTender(BaseModel):
    """The exact object every connector must return.

    All values are strings (currency/date formats vary across portals and are
    kept as normalized strings). Connectors leave ``status`` empty; the dedup
    engine assigns the final value.
    """

    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Portal identifier: 'GeM' or 'CPPP'.")
    tender_id: str = Field(description="Portal's unique tender identifier.")
    title: str = Field(description="Tender title, whitespace-normalized.")
    department: str = Field(default="", description="Issuing department.")
    organisation: str = Field(default="", description="Issuing organisation.")
    estimated_value: str = Field(default="", description="As published (raw).")
    published_date: str = Field(description="ISO 8601 publication date.")
    closing_date: str = Field(default="", description="ISO 8601 deadline.")
    last_updated: str = Field(description="ISO 8601 last modification on portal.")
    status: str = Field(default="", description="Set by the dedup engine.")
    tender_url: str = Field(description="Link to the tender page.")
    document_url: str = Field(default="", description="Link to tender document.")

    def content_payload(self) -> dict[str, str]:
        """Return the field subset used to compute the dedup content hash.

        Excludes ``last_updated`` and ``status`` so that re-observing an
        unchanged tender produces an identical hash.
        """
        return self.model_dump(exclude=set(HASH_EXCLUDED_FIELDS))


# --------------------------------------------------------------------------- #
# API response models (see engineering_docs/04_API_CONTRACTS.md)
# --------------------------------------------------------------------------- #


class TenderRead(StandardTender):
    """A stored tender as returned by the API: the standard schema plus its id."""

    id: int = Field(description="Database primary key.")


class TenderListResponse(BaseModel):
    """Paginated tender list for ``GET /tenders``."""

    items: list[TenderRead]
    total: int
    page: int
    page_size: int


class StatsResponse(BaseModel):
    """Dashboard summary cards for ``GET /stats``."""

    total_tenders: int
    new_today: int
    updated_today: int
    last_run_at: str | None = None


class RefreshResponse(BaseModel):
    """Acknowledgement for ``POST /refresh``."""

    run_id: str
    status: str


class SourceRunStat(BaseModel):
    """Per-source outcome within a discovery run."""

    source: str
    discovered: int = 0
    new: int = 0
    updated: int = 0
    failed: int = 0
    errors: list[str] = Field(default_factory=list)


class RunReport(BaseModel):
    """Report of a discovery run for ``GET /runs/latest``."""

    run_id: str
    started_at: str
    finished_at: str | None = None
    duration_seconds: float | None = None
    status: str
    sources: list[SourceRunStat] = Field(default_factory=list)
