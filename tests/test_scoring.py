"""Tests for the explainable scoring engine."""

from __future__ import annotations

from app.qualification.taxonomy import Tag, ValueBand
from app.qualification.weights import ScoreParameter
from app.services.scoring import ScoringEngine

eng = ScoringEngine()


def test_deferred_params_are_none_not_zero() -> None:
    result = eng.score(tags=[Tag.AI_ML], value_band=ValueBand.TEN_CR_PLUS)
    assert result.sub_score(ScoreParameter.QUALIFICATION_MATCH) is None
    assert result.sub_score(ScoreParameter.WIN_PROBABILITY) is None
    # Competition needs the document in Increment 1.
    assert result.sub_score(ScoreParameter.COMPETITION) is None


def test_strategic_plus_financial_gives_50pct_coverage() -> None:
    result = eng.score(tags=[Tag.AI_ML], value_band=ValueBand.TEN_CR_PLUS)
    assert result.coverage_pct == 50  # Strategic Fit (30%) + Financial (20%)
    # A single Tier-1 tag scores 85; the 10Cr+ band scores 100.
    assert result.sub_score(ScoreParameter.STRATEGIC_FIT) == 85.0
    assert result.sub_score(ScoreParameter.FINANCIAL) == 100.0
    # (85*0.30 + 100*0.20) / 0.50 = 91.0
    assert result.provisional_score == 91.0


def test_multiple_tier1_tags_reach_full_fit() -> None:
    result = eng.score(
        tags=[Tag.PMU, Tag.AI_ML, Tag.CONSULTING, Tag.DIGITAL_TRANSFORMATION],
        value_band=ValueBand.TEN_CR_PLUS,
    )
    assert result.sub_score(ScoreParameter.STRATEGIC_FIT) == 100.0
    assert result.provisional_score == 100.0


def test_unknown_value_gives_30pct_coverage() -> None:
    result = eng.score(tags=[Tag.CLOUD], value_band=ValueBand.UNKNOWN)
    # Only Strategic Fit computable → 30% of the model weight.
    assert result.coverage_pct == 30
    assert result.sub_score(ScoreParameter.FINANCIAL) is None
    # Tier-2 only tag → 60.
    assert result.provisional_score == 60.0


def test_tier1_outscores_tier2() -> None:
    t1 = eng.score(tags=[Tag.PMU], value_band=ValueBand.UNKNOWN).provisional_score
    t2 = eng.score(tags=[Tag.CLOUD], value_band=ValueBand.UNKNOWN).provisional_score
    assert t1 is not None and t2 is not None and t1 > t2


def test_no_tags_scores_zero_fit() -> None:
    result = eng.score(tags=[], value_band=ValueBand.ONE_TO_5CR)
    assert result.sub_score(ScoreParameter.STRATEGIC_FIT) == 0.0


def test_breakdown_covers_all_five_parameters() -> None:
    result = eng.score(tags=[Tag.AI_ML], value_band=ValueBand.ONE_TO_5CR)
    params = {item.parameter for item in result.breakdown}
    assert params == set(ScoreParameter)
    # Every item carries a rationale.
    assert all(item.rationale for item in result.breakdown)
