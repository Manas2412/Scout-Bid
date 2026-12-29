"""Tests for the NormalizerService and its date/text helpers."""

from __future__ import annotations

import pytest
from app.services.normalizer import (
    NormalizationError,
    NormalizerService,
    clean_text,
    parse_date_to_iso,
)


@pytest.fixture
def normalizer() -> NormalizerService:
    return NormalizerService()


def _raw(**overrides: str) -> dict[str, str]:
    base = {
        "source": "GeM",
        "tender_id": "GEM2026001234",
        "title": "Supply of Laptops",
        "published_date": "2026-07-20",
        "tender_url": "https://bidplus.gem.gov.in/bid/1",
    }
    base.update(overrides)
    return base


# --- clean_text ---------------------------------------------------------- #


def test_clean_text_collapses_whitespace() -> None:
    assert clean_text("  Supply   of\n Laptops \t") == "Supply of Laptops"


def test_clean_text_handles_none_and_numbers() -> None:
    assert clean_text(None) == ""
    assert clean_text(1000000) == "1000000"


# --- parse_date_to_iso --------------------------------------------------- #


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-07-20", "2026-07-20"),
        ("20-07-2026", "2026-07-20"),
        ("20/07/2026", "2026-07-20"),
        ("20-Jul-2026", "2026-07-20"),
        ("", ""),
        ("not a date", ""),
    ],
)
def test_parse_date_only(value: str, expected: str) -> None:
    assert parse_date_to_iso(value) == expected


def test_parse_date_with_time_gets_ist_offset() -> None:
    result = parse_date_to_iso("20-07-2026 17:30")
    assert result.startswith("2026-07-20T17:30")
    assert result.endswith("+05:30")


def test_parse_dayfirst_ambiguous() -> None:
    # 03/04/2026 is 3 April (day-first), not 4 March.
    assert parse_date_to_iso("03/04/2026") == "2026-04-03"


def test_iso_dates_are_never_day_swapped() -> None:
    # Regression: ISO YYYY-MM-DD must not be reinterpreted day-first.
    assert parse_date_to_iso("2026-08-05") == "2026-08-05"
    assert parse_date_to_iso("2026-08-05T17:00:00+05:30") == "2026-08-05T17:00:00+05:30"


def test_utc_iso_is_converted_to_ist() -> None:
    # 15:00 UTC == 20:30 IST the same day.
    assert parse_date_to_iso("2026-07-22T15:00:00Z") == "2026-07-22T20:30:00+05:30"


# --- NormalizerService --------------------------------------------------- #


def test_normalize_produces_standard_tender(normalizer: NormalizerService) -> None:
    tender = normalizer.normalize(_raw(title="  Supply   of  Laptops "))
    assert tender.title == "Supply of Laptops"
    assert tender.published_date == "2026-07-20"


def test_optional_fields_default_to_empty_string(
    normalizer: NormalizerService,
) -> None:
    tender = normalizer.normalize(_raw())
    assert tender.department == ""
    assert tender.closing_date == ""
    assert tender.document_url == ""


def test_last_updated_defaults_to_published_date(
    normalizer: NormalizerService,
) -> None:
    tender = normalizer.normalize(_raw())  # no last_updated supplied
    assert tender.last_updated == "2026-07-20"


def test_last_updated_kept_when_supplied(normalizer: NormalizerService) -> None:
    tender = normalizer.normalize(_raw(last_updated="25-07-2026"))
    assert tender.last_updated == "2026-07-25"


def test_status_is_forced_empty(normalizer: NormalizerService) -> None:
    # Even if a connector wrongly supplies status, the normalizer clears it.
    tender = normalizer.normalize(_raw(status="Updated"))
    assert tender.status == ""


@pytest.mark.parametrize("missing_field", ["tender_id", "title", "tender_url"])
def test_missing_essential_field_raises(
    normalizer: NormalizerService, missing_field: str
) -> None:
    raw = _raw()
    del raw[missing_field]
    with pytest.raises(NormalizationError):
        normalizer.normalize(raw)


def test_blank_tender_id_raises(normalizer: NormalizerService) -> None:
    with pytest.raises(NormalizationError):
        normalizer.normalize(_raw(tender_id="   "))
