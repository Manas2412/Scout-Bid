"""Normalization service.

Converts a connector's *raw* dict (already keyed by Standard Schema field names,
but with messy values) into a validated ``StandardTender``:

- collapses and strips whitespace on text fields,
- parses portal date formats into ISO 8601 (IST where a time is present),
- fills optional fields with ``""`` and defaults ``last_updated`` to
  ``published_date`` when the portal gives no modification date,
- forces ``status`` to ``""`` (only the dedup engine assigns status).

Field *mapping* per source is the connector/parser's job; this service is
source-agnostic so all connectors share one normalizer.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from dateutil import parser as date_parser

from app.core.logging import get_logger
from app.schemas.tender import StandardTender

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

_TEXT_FIELDS = ("source", "tender_id", "title", "department", "organisation")
_DATE_FIELDS = ("published_date", "closing_date", "last_updated")
_PASSTHROUGH_FIELDS = ("estimated_value", "tender_url", "document_url")

# Fields that must be non-empty after cleaning for a record to be usable.
# An empty tender_id in particular would corrupt the (source, tender_id) key.
_ESSENTIAL_FIELDS = ("source", "tender_id", "title", "published_date", "tender_url")


class NormalizationError(ValueError):
    """Raised when a raw record lacks essential fields and must be skipped."""


# Explicit formats tried before falling back to a lenient day-first parse.
_KNOWN_DATE_FORMATS = (
    "%d-%b-%Y %I:%M %p",
    "%d-%b-%Y",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %I:%M %p",
    "%d/%m/%Y",
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
)

_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(value: Any) -> str:
    """Collapse internal whitespace and strip. Non-strings become ``""``/str."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return _WHITESPACE_RE.sub(" ", text).strip()


def parse_date_to_iso(value: Any) -> str:
    """Parse a portal date string into ISO 8601, or ``""`` if unparseable.

    Date-only inputs return ``YYYY-MM-DD``; inputs carrying a time return a full
    timestamp in IST (``+05:30``).
    """
    text = clean_text(value)
    if not text:
        return ""

    parsed = _try_iso(text) or _try_known_formats(text) or _try_lenient(text)
    if parsed is None:
        logger.warning("unparseable date", extra={"value": text})
        return ""

    has_time = bool(re.search(r"\d[:.]\d", text))
    if not has_time:
        return parsed.date().isoformat()
    # Normalize every timestamp to IST: assume IST when naive, else convert.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    else:
        parsed = parsed.astimezone(IST)
    return parsed.isoformat()


def _try_iso(text: str) -> datetime | None:
    """Parse ISO 8601 (incl. offset/``Z``) so YYYY-MM-DD is never day-swapped."""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _try_known_formats(text: str) -> datetime | None:
    for fmt in _KNOWN_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _try_lenient(text: str) -> datetime | None:
    try:
        return date_parser.parse(text, dayfirst=True)
    except (ValueError, OverflowError):
        return None


class NormalizerService:
    """Normalize raw connector output into the Standard Tender Schema."""

    def normalize(self, raw: dict[str, Any]) -> StandardTender:
        """Return a validated ``StandardTender`` built from a raw dict.

        Raises ``NormalizationError`` when an essential field (source,
        tender_id, title, published_date, tender_url) is empty after cleaning,
        so the caller can count the record as failed and continue with the rest.
        """
        fields: dict[str, str] = {}

        for key in _TEXT_FIELDS:
            fields[key] = clean_text(raw.get(key, ""))
        for key in _DATE_FIELDS:
            fields[key] = parse_date_to_iso(raw.get(key, ""))
        for key in _PASSTHROUGH_FIELDS:
            fields[key] = clean_text(raw.get(key, ""))

        # last_updated defaults to published_date when the portal gives none.
        if not fields["last_updated"]:
            fields["last_updated"] = fields["published_date"]

        # status is never taken from connectors; the dedup engine sets it.
        fields["status"] = ""

        missing = [name for name in _ESSENTIAL_FIELDS if not fields[name]]
        if missing:
            raise NormalizationError(f"missing essential fields: {', '.join(missing)}")

        return StandardTender(**fields)
