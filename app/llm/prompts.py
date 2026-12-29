"""Versioned prompt templates for LLM enrichment (Phase 2, Increment 2 part B).

``PROMPT_VERSION`` is stamped into ``model_version`` and the LLM cache signature,
so bumping a prompt invalidates cached outputs and forces a clean re-run
(engineering_docs/08_PHASE2_PLAN.md §7). All task prompts request compact JSON so
the enricher can parse deterministically; the summary returns plain text.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.qualification.taxonomy import Tag

# Bump when any prompt below OR its downstream scoring changes materially. The
# version is part of the LLM cache signature and model_version, so bumping it
# invalidates every previously cached enrichment and forces a clean recompute.
# History: bedrock-v1 (generic competition) -> bedrock-v2 (specific-criteria
# prompt) -> bedrock-v3 (v2 was reused across the prompt change WITHOUT a bump,
# so stale generic competition=100 rows survived; this bump retired them) ->
# bedrock-v4 (added the estimated-value extraction prompt, Increment 3 / D29) ->
# bedrock-v5 (rule parser now reads GeM's "Estimated Bid Value" next-line field so
# value is recovered deterministically; the bump forces a re-qualify over rows
# cached under v4 despite unchanged content, per the D28 skip — see D29).
PROMPT_VERSION = "bedrock-v5"

_TAG_VOCAB = ", ".join(t.value for t in Tag)


def tag_disambiguation_prompt(*, title: str, body_excerpt: str) -> str:
    """Prompt: assign controlled tags when the rule tagger found none."""
    return (
        "You classify Indian government tenders for an IT / management-consulting "
        "firm.\n"
        f"Choose ONLY from these controlled tags: {_TAG_VOCAB}.\n"
        "Decide from the TITLE primarily; use the description only for context. "
        "Assign every tag that describes the core scope of work. If none apply, "
        "return an empty list (do NOT force a tag for goods, civil works, or "
        "pure hardware procurement).\n"
        f"TITLE: {title}\n"
        f"DESCRIPTION (may be noisy portal text): {body_excerpt}\n"
        'Return ONLY compact JSON: {"tags": ["Tag", ...]}.'
    )


def eligibility_criteria_prompt(*, document_excerpt: str) -> str:
    """Prompt: extract THIS tender's specific bidder-eligibility criteria.

    Must capture concrete, tender-stated figures — not generic portal / GeM /
    CPPP boilerplate or standard GTC. If only boilerplate is present with no
    tender-specific criteria, ``has_specific_criteria`` is false and the numeric
    fields are null, so the enricher reports Competition as insufficient-data
    rather than emitting a default (DECISIONS D26).
    """
    return (
        "You are reading ONE Indian government tender document. Extract only the "
        "bidder-eligibility / qualification criteria that THIS tender explicitly "
        "states — the actual figures. Ignore generic portal terms, GeM/CPPP "
        "boilerplate, and standard general terms & conditions. If the document "
        "states no tender-specific eligibility criteria (only boilerplate), set "
        "has_specific_criteria=false and leave every figure null/empty.\n"
        "Return ONLY compact JSON with exactly these keys:\n"
        '{"has_specific_criteria": true|false, '
        '"min_annual_turnover_inr": <integer rupees or null>, '
        '"min_experience_years": <integer or null>, '
        '"similar_projects_required": <integer count or null>, '
        '"certifications": ["<named standard>", ...]}\n'
        "- min_annual_turnover_inr: the specific minimum average annual turnover "
        "required, in whole rupees (convert crore/lakh; ₹50 Cr → 500000000).\n"
        "- min_experience_years: the specific minimum years of experience required.\n"
        "- similar_projects_required: the specific number of similar past projects "
        "required.\n"
        "- certifications: specific named standards required (e.g. CMMI Level 5, "
        "ISO 27001). Never include generic phrases.\n"
        f"DOCUMENT:\n{document_excerpt}"
    )


def estimated_value_prompt(*, document_excerpt: str) -> str:
    """Prompt: recover THIS tender's headline estimated/contract value.

    Used only when the rule-based parser found no labelled value. Must return the
    tender's own estimated/contract/budget value in whole rupees — never the EMD,
    tender fee, penalty, or a unit rate — and ``null`` when the document states no
    such value, so an unpublished value is never fabricated (DECISIONS D29).
    """
    return (
        "You are reading ONE Indian government tender document. Find the tender's "
        "headline ESTIMATED / CONTRACT / BUDGET value — the total value of the "
        "work or procurement. Do NOT return the EMD / earnest money, the tender "
        "document fee, a penalty amount, or a per-unit rate. If the document "
        "states no such overall value, return null — never guess.\n"
        "Convert to whole rupees (₹1 crore = 10000000; ₹1 lakh = 100000).\n"
        'Return ONLY compact JSON: {"estimated_value_inr": <integer rupees or '
        "null>}.\n"
        f"DOCUMENT:\n{document_excerpt}"
    )


def summary_prompt(*, title: str, tags: Sequence[str], value_band: str) -> str:
    """Prompt: a short, factual opportunity summary for a reviewer."""
    return (
        "Write a two-sentence, factual summary of this opportunity for a bid "
        "reviewer. No marketing language, no speculation.\n"
        f"TITLE: {title}\n"
        f"TAGS: {', '.join(tags) if tags else 'none'}\n"
        f"VALUE BAND: {value_band}\n"
        "Return only the summary text."
    )


def template_summary(*, title: str, tags: Sequence[str], value_band: str) -> str:
    """Deterministic fallback summary when the LLM is disabled or errors."""
    tag_part = ", ".join(tags) if tags else "no in-scope tags"
    return f"{title.strip()[:180]} — {tag_part}; value band {value_band}."
