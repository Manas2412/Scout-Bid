"""Qualification taxonomy — the controlled vocabularies for Phase 2.

Everything the qualification layer classifies against lives here so the
vocabulary is defined once and unit-tested: domain **tags**, their **priority
tiers** (driving Strategic Fit), the **excluded categories** (the out-of-scope
gate), the reviewer **reason codes** (the labelled-dataset vocabulary), and the
**value bands**. Keyword rules are intentionally simple and deterministic — no
LLM in Increment 1 (see engineering_docs/08_PHASE2_PLAN.md §16).

All matching is case-insensitive on a normalized (collapsed-whitespace,
lower-cased) haystack built from a tender's title, department, and organisation.
"""

from __future__ import annotations

from enum import Enum

# --------------------------------------------------------------------------- #
# Domain tags (problem statement In-Scope list)
# --------------------------------------------------------------------------- #


class Tag(str, Enum):
    """Canonical domain tags assigned to opportunities."""

    PMU = "PMU"
    AI_ML = "AI/ML"
    GENAI = "GenAI"
    DATA = "Data"
    CLOUD = "Cloud"
    CYBERSECURITY = "Cybersecurity"
    CONSULTING = "Consulting"
    ENTERPRISE_ARCHITECTURE = "Enterprise Architecture"
    DIGITAL_TRANSFORMATION = "Digital Transformation"
    APP_PLATFORM = "App/Platform Development"
    SMART_GOVERNANCE = "Smart Governance"


# Keyword → tag. First-match-wins per keyword; a tender may collect many tags.
# Keep phrases lower-case; matching lower-cases the haystack.
TAG_KEYWORDS: dict[Tag, tuple[str, ...]] = {
    Tag.GENAI: (
        "generative ai",
        "genai",
        "llm",
        "large language model",
        "foundation model",
    ),
    Tag.AI_ML: (
        "artificial intelligence",
        "machine learning",
        " ai ",
        "ai/ml",
        "ml model",
        "deep learning",
        "computer vision",
        "nlp",
        "predictive analytics",
    ),
    Tag.PMU: (
        "pmu",
        "project management unit",
        "programme management",
        "program management",
        "program management unit",
    ),
    Tag.DATA: (
        "data analytics",
        "data governance",
        "data platform",
        "data lake",
        "data warehouse",
        "big data",
        "business intelligence",
        "dashboard",
    ),
    Tag.CLOUD: ("cloud", "iaas", "paas", "saas", "kubernetes", "migration to cloud"),
    Tag.CYBERSECURITY: (
        "cyber security",
        "cybersecurity",
        "information security",
        "soc ",
        "vapt",
        "security audit",
        "iso 27001",
    ),
    Tag.ENTERPRISE_ARCHITECTURE: (
        "enterprise architecture",
        "solution architecture",
        "togaf",
    ),
    Tag.DIGITAL_TRANSFORMATION: (
        "digital transformation",
        "digitalization",
        "digitisation",
        "digitization",
        "e-governance",
        "egovernance",
    ),
    Tag.CONSULTING: (
        "consulting",
        "consultancy",
        "advisory",
        "consultant",
        "technical assistance",
        "capacity building",
    ),
    Tag.APP_PLATFORM: (
        "application development",
        "software development",
        "portal development",
        "platform development",
        "web application",
        "mobile application",
        "system integration",
        "software platform",
    ),
    Tag.SMART_GOVERNANCE: (
        "smart city",
        "smart governance",
        "citizen service",
        "governance platform",
    ),
}

# Strategic-Fit priority tiers. Tier 1 = core to EY's digital/emerging/consulting
# portfolio; Tier 2 = relevant but adjacent.
TIER_1_TAGS: frozenset[Tag] = frozenset(
    {
        Tag.PMU,
        Tag.AI_ML,
        Tag.GENAI,
        Tag.DIGITAL_TRANSFORMATION,
        Tag.CONSULTING,
        Tag.ENTERPRISE_ARCHITECTURE,
    }
)
TIER_2_TAGS: frozenset[Tag] = frozenset(
    {
        Tag.DATA,
        Tag.CLOUD,
        Tag.CYBERSECURITY,
        Tag.APP_PLATFORM,
        Tag.SMART_GOVERNANCE,
    }
)


# --------------------------------------------------------------------------- #
# Excluded categories (problem statement Out-of-Scope list) — the hard gate
# --------------------------------------------------------------------------- #


class ExcludedCategory(str, Enum):
    """Categories that disqualify a tender regardless of any domain tags."""

    CIVIL_WORKS = "civil_works"
    HARDWARE_ONLY = "hardware_only"
    GOODS_COMMODITIES = "goods_commodities"
    FACILITY_MANAGEMENT = "facility_management"
    MANPOWER_OUTSOURCING = "manpower_outsourcing"


EXCLUSION_KEYWORDS: dict[ExcludedCategory, tuple[str, ...]] = {
    ExcludedCategory.CIVIL_WORKS: (
        "civil work",
        "civil works",
        "construction of",
        "road construction",
        "building construction",
        "boundary wall",
        "renovation",
        "rehabilitation",
        "retrofitting",
        "strengthening work",
        "widening",
        "bridge",
        "highway",
        # Real-estate / premises (office space rental): out of scope.
        "premises required",
        "premises for",
        "hiring of premises",
        "lease of premises",
    ),
    ExcludedCategory.HARDWARE_ONLY: (
        "supply of laptop",
        "supply of desktop",
        "supply of computer",
        "supply of printer",
        "supply of furniture",
        "procurement of hardware",
        "supply of hardware",
        "rack server",
        "server rack",
    ),
    # Generic goods / chemicals / spares procurement — not a services engagement.
    # Specific commodity terms only (never a bare "supply of", which would wrongly
    # exclude "supply of software/managed services"); the title-tag gate already
    # drops any goods tender with no in-scope title tag.
    ExcludedCategory.GOODS_COMMODITIES: (
        "anhydrous ammonia",
        "ammonia",
        "horse shoe",
        "angle grinder",
        "spare parts",
        "spares",
        "chemical",
        "chemicals",
        "bitumen",
        "cement",
        "fertiliser",
        "fertilizer",
        "lubricant",
        "consumables",
    ),
    ExcludedCategory.FACILITY_MANAGEMENT: (
        "facility management",
        "housekeeping",
        "sanitation",
        "catering",
        "security guard",
    ),
    ExcludedCategory.MANPOWER_OUTSOURCING: (
        "manpower outsourcing",
        "supply of manpower",
        "outsourcing of manpower",
        "hiring of manpower",
        "provision of manpower",
    ),
}

# Tags that, when present, protect a tender from a *weak* hardware/manpower
# exclusion (a "digital transformation … including hardware" is still in scope).
STRONG_INSCOPE_TAGS: frozenset[Tag] = TIER_1_TAGS


# --------------------------------------------------------------------------- #
# Value bands (problem statement: >₹1Cr min, higher ₹5Cr+, highest ₹10Cr+)
# --------------------------------------------------------------------------- #

ONE_CRORE = 10_000_000
FIVE_CRORE = 50_000_000
TEN_CRORE = 100_000_000


class ValueBand(str, Enum):
    """Bucketed estimated value."""

    UNKNOWN = "unknown"
    BELOW_1CR = "<1Cr"
    ONE_TO_5CR = "1-5Cr"
    FIVE_TO_10CR = "5-10Cr"
    TEN_CR_PLUS = "10Cr+"


# --------------------------------------------------------------------------- #
# Reviewer reason codes (the labelled-dataset vocabulary) — problem statement §8
# --------------------------------------------------------------------------- #


class Decision(str, Enum):
    """Human-in-the-loop decision."""

    PURSUE = "Pursue"
    DROP = "Drop"
    MONITOR = "Monitor"


# Controlled reason codes, grouped by the decision they justify. The API
# validates a submitted reason code against the union of these.
REASON_CODES: dict[Decision, tuple[str, ...]] = {
    Decision.PURSUE: (
        "strategic_client",
        "large_value",
        "strong_references",
        "existing_relationship",
        "favorable_eligibility",
    ),
    Decision.DROP: (
        "low_value",
        "unfavorable_eligibility",
        "non_core_domain",
        "jv_requirement",
        "excessive_competition",
        "geographic_limitation",
    ),
    Decision.MONITOR: (
        "value_unconfirmed",
        "awaiting_corrigendum",
        "borderline_relevance",
    ),
}

ALL_REASON_CODES: frozenset[str] = frozenset(
    code for codes in REASON_CODES.values() for code in codes
)


def value_to_band(value_numeric: int | None) -> ValueBand:
    """Map a numeric rupee value to its band; ``None`` → ``UNKNOWN``."""
    if value_numeric is None:
        return ValueBand.UNKNOWN
    if value_numeric < ONE_CRORE:
        return ValueBand.BELOW_1CR
    if value_numeric < FIVE_CRORE:
        return ValueBand.ONE_TO_5CR
    if value_numeric < TEN_CRORE:
        return ValueBand.FIVE_TO_10CR
    return ValueBand.TEN_CR_PLUS
