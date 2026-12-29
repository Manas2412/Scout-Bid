"""Deduplication engine — the most important logic in the system.

Uniqueness key is ``(source, tender_id)``; the database enforces it as a hard
backstop. For each normalized tender:

    not in DB          -> INSERT, stored status "New"
    hash changed       -> UPDATE, stored status "Updated", refresh last_updated
    hash unchanged     -> IGNORE, refresh last_seen only

``content_hash`` is a SHA-256 over the normalized JSON *excluding*
``last_updated`` and ``status`` (see ``StandardTender.content_payload``), so
re-observing an unchanged tender yields an identical hash.

Stored status vs. run disposition are distinct:
- *disposition* (INSERTED / UPDATED / UNCHANGED) describes what this run did and
  feeds the run report counts;
- *stored status* (New / Updated / Existing) is what the dashboard filters on.
  A New/Updated record seen again unchanged on the *same day* keeps its status
  so the "New/Updated Today" cards stay accurate across repeated refreshes; on a
  later day an unchanged observation demotes it to "Existing".
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from enum import Enum

from app.core.logging import get_logger
from app.database.models import Tender
from app.database.repository import TenderRepository, apply_standard_fields
from app.schemas.tender import StandardTender, TenderStatus

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


class Disposition(str, Enum):
    """What a single run did with one observed tender."""

    INSERTED = "inserted"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


def compute_content_hash(tender: StandardTender) -> str:
    """Return a deterministic SHA-256 over the tender's hashable content."""
    payload = tender.content_payload()
    blob = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class DeduplicationService:
    """Decide insert / update / ignore for normalized tenders."""

    def __init__(
        self,
        repository: TenderRepository,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repository
        self._clock = clock or (lambda: datetime.now(IST))

    def process(self, tender: StandardTender) -> Disposition:
        """Insert, update, or ignore ``tender``; return what happened."""
        now = self._clock()
        now_iso = now.isoformat()
        new_hash = compute_content_hash(tender)

        existing = self._repo.get_by_source_and_id(tender.source, tender.tender_id)
        if existing is None:
            return self._insert(tender, new_hash, now_iso)
        if existing.content_hash != new_hash:
            return self._update(existing, tender, new_hash, now_iso)
        return self._ignore(existing, now)

    # --- branches --------------------------------------------------------- #

    def _insert(
        self, tender: StandardTender, content_hash: str, now_iso: str
    ) -> Disposition:
        row = Tender()
        apply_standard_fields(row, tender)
        row.content_hash = content_hash
        row.status = TenderStatus.NEW.value
        row.last_seen = now_iso
        self._repo.add(row)
        logger.info(
            "tender inserted",
            extra={"source": tender.source, "tender_id": tender.tender_id},
        )
        return Disposition.INSERTED

    def _update(
        self, row: Tender, tender: StandardTender, content_hash: str, now_iso: str
    ) -> Disposition:
        apply_standard_fields(row, tender)
        row.content_hash = content_hash
        row.status = TenderStatus.UPDATED.value
        row.last_seen = now_iso
        self._repo.flush()
        logger.info(
            "tender updated",
            extra={"source": tender.source, "tender_id": tender.tender_id},
        )
        return Disposition.UPDATED

    def _ignore(self, row: Tender, now: datetime) -> Disposition:
        row.status = self._resolve_unchanged_status(row.status, row.last_seen, now)
        row.last_seen = now.isoformat()
        self._repo.flush()
        return Disposition.UNCHANGED

    # --- helpers ---------------------------------------------------------- #

    @staticmethod
    def _resolve_unchanged_status(
        prev_status: str, prev_last_seen: str, now: datetime
    ) -> str:
        """Keep a same-day New/Updated status; otherwise demote to Existing."""
        today = now.date().isoformat()
        if prev_status in {TenderStatus.NEW.value, TenderStatus.UPDATED.value}:
            if prev_last_seen[:10] == today:
                return prev_status
        return TenderStatus.EXISTING.value
