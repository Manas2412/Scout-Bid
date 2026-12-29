"""Eligibility gate — the deterministic hard filter (Increment 1).

A tender passes only if it is in-scope (has a domain tag AND is not an excluded
category) and, where its value is known, meets the minimum value. An **unknown**
value never drops a tender — it routes to *Monitor* so a human can check the
document (GeM listings frequently omit value). Failing tenders are kept, flagged
with a ``gate_reason``, never deleted (see engineering_docs/08_PHASE2_PLAN.md §9).

The gate is pure and dependency-light: it consumes a classification result and a
parsed numeric value and returns a verdict, so it is trivially unit-tested.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.qualification.taxonomy import ONE_CRORE, Decision
from app.services.classifier import ClassificationResult


class GateReason(str, Enum):
    """Why a tender did or did not pass the eligibility gate."""

    PASSED = "passed"
    OUT_OF_SCOPE_DOMAIN = "out_of_scope_domain"
    EXCLUDED_CATEGORY = "excluded_category"
    BELOW_MIN_VALUE = "below_min_value"
    VALUE_UNCONFIRMED = "value_unconfirmed"  # passes, but flagged for review


@dataclass
class EligibilityResult:
    """Verdict of the eligibility gate."""

    passed: bool
    reason: GateReason
    # Suggested initial human bucket; the reviewer can always override.
    suggested_decision: Decision


class EligibilityGate:
    """Applies the in-scope + minimum-value rules."""

    def __init__(self, min_value_inr: int = ONE_CRORE) -> None:
        self._min_value = min_value_inr

    def evaluate(
        self, classification: ClassificationResult, value_numeric: int | None
    ) -> EligibilityResult:
        """Return the gate verdict for one tender.

        Rules, in order:
        1. An excluded category with no strong *title* tag → fail.
        2. No in-scope *title* tag → fail (body-only tags do not count).
        3. Value known and below the minimum → fail.
        4. Value unknown → pass, but suggest *Monitor*.
        5. Otherwise → pass, suggest *Pursue* (subject to human review).
        """
        if (
            classification.excluded_categories
            and not classification.has_strong_inscope_tag
        ):
            return EligibilityResult(False, GateReason.EXCLUDED_CATEGORY, Decision.DROP)
        # Domain gate: a tender clears ONLY with a title tag. Body-only tags (from
        # bid-PDF boilerplate / portal detail text) never pass a tender through.
        if not classification.has_title_tag:
            return EligibilityResult(
                False, GateReason.OUT_OF_SCOPE_DOMAIN, Decision.DROP
            )
        if value_numeric is not None and value_numeric < self._min_value:
            return EligibilityResult(False, GateReason.BELOW_MIN_VALUE, Decision.DROP)
        if value_numeric is None:
            return EligibilityResult(
                True, GateReason.VALUE_UNCONFIRMED, Decision.MONITOR
            )
        return EligibilityResult(True, GateReason.PASSED, Decision.PURSUE)
