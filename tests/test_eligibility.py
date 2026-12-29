"""Tests for the eligibility gate."""

from __future__ import annotations

from app.qualification.taxonomy import Decision, ExcludedCategory, Tag
from app.services.classifier import ClassificationResult
from app.services.eligibility import EligibilityGate, GateReason

gate = EligibilityGate(min_value_inr=10_000_000)


def _cls(
    tags: list[Tag], excluded: list[ExcludedCategory] | None = None
) -> ClassificationResult:
    # Treat the given tags as title-derived (authoritative): the gate trusts
    # title tags for the strong-in-scope override (see DECISIONS D21).
    return ClassificationResult(title_tags=tags, excluded_categories=excluded or [])


def test_passes_inscope_above_min() -> None:
    result = gate.evaluate(_cls([Tag.AI_ML]), 20_000_000)
    assert result.passed
    assert result.reason is GateReason.PASSED
    assert result.suggested_decision is Decision.PURSUE


def test_unknown_value_passes_as_monitor() -> None:
    result = gate.evaluate(_cls([Tag.CLOUD]), None)
    assert result.passed
    assert result.reason is GateReason.VALUE_UNCONFIRMED
    assert result.suggested_decision is Decision.MONITOR


def test_below_min_value_fails() -> None:
    result = gate.evaluate(_cls([Tag.CONSULTING]), 4_000_000)
    assert not result.passed
    assert result.reason is GateReason.BELOW_MIN_VALUE


def test_no_tags_out_of_scope() -> None:
    result = gate.evaluate(_cls([]), 50_000_000)
    assert not result.passed
    assert result.reason is GateReason.OUT_OF_SCOPE_DOMAIN


def test_excluded_category_fails_even_with_high_value() -> None:
    result = gate.evaluate(_cls([], [ExcludedCategory.CIVIL_WORKS]), 500_000_000)
    assert not result.passed
    assert result.reason is GateReason.EXCLUDED_CATEGORY


def test_strong_inscope_tag_overrides_weak_exclusion() -> None:
    # A digital-transformation programme that also mentions hardware stays in.
    result = gate.evaluate(
        _cls([Tag.DIGITAL_TRANSFORMATION], [ExcludedCategory.HARDWARE_ONLY]),
        20_000_000,
    )
    assert result.passed
