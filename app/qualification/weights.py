"""Scoring weights and coverage configuration.

The five-parameter weighted model from the problem statement (§7). Weights live
here — not inlined in the scorer — so re-weighting is a config change, and so the
two EY-data-dependent parameters activate cleanly when that data arrives, with no
change to the scoring interface (see engineering_docs/08_PHASE2_PLAN.md §3, §10).

Per-record *coverage* is computed dynamically by the scorer from which
sub-scores it could actually compute, so an honest "Provisional Score (N%
coverage)" is reported rather than a single fabricated number.
"""

from __future__ import annotations

from enum import Enum


class ScoreParameter(str, Enum):
    """The five scoring parameters of the qualification model."""

    STRATEGIC_FIT = "strategic_fit"
    FINANCIAL = "financial"
    QUALIFICATION_MATCH = "qualification_match"
    WIN_PROBABILITY = "win_probability"
    COMPETITION = "competition"


# Problem-statement weights (must sum to 1.0).
WEIGHTS: dict[ScoreParameter, float] = {
    ScoreParameter.STRATEGIC_FIT: 0.30,
    ScoreParameter.FINANCIAL: 0.20,
    ScoreParameter.QUALIFICATION_MATCH: 0.25,
    ScoreParameter.WIN_PROBABILITY: 0.15,
    ScoreParameter.COMPETITION: 0.10,
}

# Parameters deferred in the prototype because they need EY credentials / history
# data that is not available yet. Always scored ``None`` — never ``0`` — so the
# UI can show them greyed as "Needs EY data" (08_PHASE2_PLAN.md §3).
DEFERRED_PARAMETERS: frozenset[ScoreParameter] = frozenset(
    {ScoreParameter.QUALIFICATION_MATCH, ScoreParameter.WIN_PROBABILITY}
)

# Parameters that additionally need the tender *document* (Increment 2). In
# Increment 1 (metadata only) these are reported as insufficient-data (``None``).
DOCUMENT_DEPENDENT_PARAMETERS: frozenset[ScoreParameter] = frozenset(
    {ScoreParameter.COMPETITION}
)
