"""Tests for the estimated-value parser."""

from __future__ import annotations

import pytest
from app.qualification.taxonomy import ValueBand
from app.services.value_parser import parse_value, parse_value_to_inr


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4500000", 4_500_000),
        ("45,00,000", 4_500_000),  # Indian grouping
        ("4,500,000", 4_500_000),  # Western grouping
        ("Rs. 1.25 Crore", 12_500_000),
        ("₹ 2 Cr", 20_000_000),
        ("45 Lakh", 4_500_000),
        ("125000000", 125_000_000),
    ],
)
def test_parses_known_formats(raw: str, expected: int) -> None:
    assert parse_value_to_inr(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "N/A", "Refer document", None])
def test_unknown_values_return_none(raw: str | None) -> None:
    assert parse_value_to_inr(raw) is None


def test_zero_and_negative_treated_as_unknown() -> None:
    assert parse_value_to_inr("0") is None
    assert parse_value_to_inr("-500") is None


@pytest.mark.parametrize(
    ("raw", "band"),
    [
        ("50 Lakh", ValueBand.BELOW_1CR),
        ("3 Crore", ValueBand.ONE_TO_5CR),
        ("7 Crore", ValueBand.FIVE_TO_10CR),
        ("12 Crore", ValueBand.TEN_CR_PLUS),
        ("", ValueBand.UNKNOWN),
    ],
)
def test_bands(raw: str, band: ValueBand) -> None:
    _, got = parse_value(raw)
    assert got is band
