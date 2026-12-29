"""Scoring engine — explainable, honest, metadata-only (Increment 1).

Computes each scoring parameter it *can* from tender metadata, renormalizes over
the parameters actually computed, and reports the resulting **Provisional Score
(0-100)** together with its **coverage %**. Parameters that need data we don't
have are scored ``None`` — never ``0`` — and recorded in the breakdown with a
status, so nothing is silently fabricated (engineering_docs/08_PHASE2_PLAN.md §3,
§10):

- Strategic Fit  — computed from domain tags.
- Financial      — computed from the value band (``None`` when value unknown).
- Competition    — insufficient data in Increment 1 (needs the tender document).
- Qualification Match / Win Probability — deferred (need EY data).

Every sub-score carries a human-readable rationale so a reviewer sees *why*.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.qualification.taxonomy import TIER_1_TAGS, TIER_2_TAGS, Tag, ValueBand
from app.qualification.weights import (
    DEFERRED_PARAMETERS,
    DOCUMENT_DEPENDENT_PARAMETERS,
    WEIGHTS,
    ScoreParameter,
)


@dataclass
class ParameterScore:
    """One parameter's contribution to the total, with its rationale."""

    parameter: ScoreParameter
    weight: float
    raw_score: float | None  # 0-100, or None when not computable
    status: str  # "computed" | "insufficient_data" | "deferred"
    rationale: str

    def as_dict(self) -> dict[str, object]:
        return {
            "parameter": self.parameter.value,
            "weight": self.weight,
            "raw_score": self.raw_score,
            "status": self.status,
            "rationale": self.rationale,
        }


@dataclass
class ScoreResult:
    """The full, explainable scoring outcome for one tender."""

    provisional_score: float | None  # 0-100 (None if nothing computable)
    coverage_pct: int  # share of model weight actually computed
    breakdown: list[ParameterScore] = field(default_factory=list)

    def sub_score(self, parameter: ScoreParameter) -> float | None:
        for item in self.breakdown:
            if item.parameter is parameter:
                return item.raw_score
        return None

    def breakdown_as_dicts(self) -> list[dict[str, object]]:
        return [item.as_dict() for item in self.breakdown]


def _score_strategic_fit(tags: list[Tag]) -> tuple[float, str]:
    """0-100 from tag relevance: Tier-1 tags dominate, Tier-2 are adjacent."""
    tier1 = [t for t in tags if t in TIER_1_TAGS]
    tier2 = [t for t in tags if t in TIER_2_TAGS]
    if tier1:
        score = min(100.0, 85.0 + 5.0 * (len(tier1) - 1))
        return score, f"{len(tier1)} core (Tier-1) tag(s): {_names(tier1)}"
    if tier2:
        score = min(80.0, 60.0 + 5.0 * (len(tier2) - 1))
        return score, f"{len(tier2)} adjacent (Tier-2) tag(s): {_names(tier2)}"
    return 0.0, "no in-scope domain tags"


# Human-readable provenance for the Financial rationale (D29). "listing" is the
# implicit default and left unlabelled; document/LLM sources are called out.
_VALUE_SOURCE_LABEL: dict[str, str] = {
    "document": "from tender document",
    "llm": "from tender document, LLM-assisted",
}


# Value band → Financial sub-score. UNKNOWN handled by the caller (→ None).
_BAND_SCORE: dict[ValueBand, float] = {
    ValueBand.BELOW_1CR: 20.0,
    ValueBand.ONE_TO_5CR: 60.0,
    ValueBand.FIVE_TO_10CR: 80.0,
    ValueBand.TEN_CR_PLUS: 100.0,
}


def _names(tags: list[Tag]) -> str:
    return ", ".join(t.value for t in tags)


class ScoringEngine:
    """Turns classification + value into an explainable provisional score."""

    def score(
        self,
        *,
        tags: list[Tag],
        value_band: ValueBand,
        value_source: str = "",
        competition: float | None = None,
        competition_rationale: str = "",
    ) -> ScoreResult:
        """Return the provisional score and full breakdown.

        ``competition`` (0-100) is supplied by LLM entry-barrier extraction
        (Increment 2, part B) when the tender document is available; when
        ``None`` the Competition parameter stays insufficient-data (Increment 1
        behavior), so coverage degrades honestly.
        """
        breakdown: list[ParameterScore] = []

        # Strategic Fit — always computable from tags.
        fit_score, fit_reason = _score_strategic_fit(tags)
        breakdown.append(
            ParameterScore(
                ScoreParameter.STRATEGIC_FIT,
                WEIGHTS[ScoreParameter.STRATEGIC_FIT],
                fit_score,
                "computed",
                fit_reason,
            )
        )

        # Financial — computable when the value band is known, whether the value
        # came from the listing or was recovered from the tender document (D29).
        if value_band is ValueBand.UNKNOWN:
            breakdown.append(
                ParameterScore(
                    ScoreParameter.FINANCIAL,
                    WEIGHTS[ScoreParameter.FINANCIAL],
                    None,
                    "insufficient_data",
                    "estimated value not stated on the listing or in the document",
                )
            )
        else:
            source = _VALUE_SOURCE_LABEL.get(value_source, "")
            reason = f"value band {value_band.value}"
            if source:
                reason += f" ({source})"
            breakdown.append(
                ParameterScore(
                    ScoreParameter.FINANCIAL,
                    WEIGHTS[ScoreParameter.FINANCIAL],
                    _BAND_SCORE[value_band],
                    "computed",
                    reason,
                )
            )

        # Competition — computable from LLM-extracted entry barriers when the
        # document is available; otherwise insufficient-data.
        for param in DOCUMENT_DEPENDENT_PARAMETERS:
            if param is ScoreParameter.COMPETITION and competition is not None:
                breakdown.append(
                    ParameterScore(
                        param,
                        WEIGHTS[param],
                        competition,
                        "computed",
                        competition_rationale or "entry-barrier signals",
                    )
                )
            else:
                breakdown.append(
                    ParameterScore(
                        param,
                        WEIGHTS[param],
                        None,
                        "insufficient_data",
                        "entry-barrier signals require the tender document",
                    )
                )

        # Qualification Match / Win Probability — deferred (need EY data).
        for param in DEFERRED_PARAMETERS:
            breakdown.append(
                ParameterScore(
                    param,
                    WEIGHTS[param],
                    None,
                    "deferred",
                    "needs EY credentials / client-history data",
                )
            )

        breakdown.sort(key=lambda p: p.parameter.value)
        provisional, coverage = _aggregate(breakdown)
        return ScoreResult(provisional, coverage, breakdown)


def _aggregate(breakdown: list[ParameterScore]) -> tuple[float | None, int]:
    """Renormalize computed sub-scores over their combined weight."""
    computed = [p for p in breakdown if p.raw_score is not None]
    total_weight = sum(p.weight for p in computed)
    if total_weight <= 0:
        return None, 0
    weighted = sum(p.raw_score * p.weight for p in computed)  # type: ignore[operator]
    provisional = round(weighted / total_weight, 1)
    coverage = round(total_weight * 100)
    return provisional, coverage
