"""Estimated-value parser.

Portals publish tender value as free-form strings — plain rupees
(``"4500000"``), Indian-grouped (``"45,00,000"``), or worded
(``"Rs. 1.25 Crore"``, ``"45 Lakh"``). This module turns them into an integer
number of rupees (paise dropped) so the eligibility gate and Financial score can
reason about magnitude. Unparseable / empty input returns ``None`` (treated as
"unknown", never zero) so an unpublished value is never mistaken for a cheap bid.

Deterministic and dependency-free (stdlib ``re`` only) — no LLM in Increment 1.
"""

from __future__ import annotations

import re

from app.core.logging import get_logger
from app.qualification.taxonomy import ValueBand, value_to_band

logger = get_logger(__name__)

_CRORE = 10_000_000
_LAKH = 100_000

# Number possibly with Indian or Western grouping and a decimal part. A leading
# minus is captured so nonsensical negatives resolve to "unknown", not a positive.
_NUMBER_RE = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)")
_CRORE_RE = re.compile(r"\b(cr|crore|crores)\b", re.IGNORECASE)
_LAKH_RE = re.compile(r"\b(lakh|lakhs|lac|lacs)\b", re.IGNORECASE)


def _to_number(raw: str) -> float | None:
    """Parse the first numeric token, stripping grouping commas."""
    match = _NUMBER_RE.search(raw)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_value_to_inr(value: str | None) -> int | None:
    """Return the tender value in whole rupees, or ``None`` if unknown.

    Handles worded magnitudes (crore/lakh) and grouped digits. Any string with
    no recognizable number returns ``None``.
    """
    if not value:
        return None
    text = value.strip()
    if not text:
        return None

    number = _to_number(text)
    if number is None:
        logger.info("unparseable value", extra={"value": text})
        return None

    if _CRORE_RE.search(text):
        number *= _CRORE
    elif _LAKH_RE.search(text):
        number *= _LAKH

    if number <= 0:
        return None
    return int(round(number))


def parse_value(value: str | None) -> tuple[int | None, ValueBand]:
    """Return ``(value_numeric, band)`` for a raw portal value string."""
    numeric = parse_value_to_inr(value)
    return numeric, value_to_band(numeric)
