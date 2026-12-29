"""Rule-based domain classifier (Increment 1, refined in Increment 2).

Assigns the controlled domain tags (``taxonomy.Tag``) and detects excluded
categories from a tender's text, using deterministic keyword rules. This is the
cheap, testable first pass; LLM tag-disambiguation is layered on in Increment 2
without changing this interface (see engineering_docs/08_PHASE2_PLAN.md §8).

Precision rule (Increment 2, DECISIONS D21): the **listing metadata** (title +
department + organisation) is authoritative. Exclusions are matched on the
metadata only — never the document body — so a civil-works / premises title is
never "rescued" by body text. Tags are tracked by source: **title tags** (from
metadata) and **document tags** (from the fetched, boilerplate-stripped body).
Only a *title* tag may trigger the strong-in-scope override in the eligibility
gate; a document-only tag broadens display coverage but cannot flip the gate.

The classifier stays source-agnostic — it never knows whether a record came from
GeM or CPPP, and it expects the document body to already be cleaned of portal
boilerplate by the caller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.qualification.taxonomy import (
    EXCLUSION_KEYWORDS,
    STRONG_INSCOPE_TAGS,
    TAG_KEYWORDS,
    ExcludedCategory,
    Tag,
)

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class ClassificationResult:
    """Tags and exclusion signals derived from a tender's text.

    Tags are kept per source. ``tags`` (the union) is what the UI/scoring show;
    ``title_tags`` is what the eligibility gate trusts for the strong-in-scope
    override. Exclusions are metadata-authoritative (title/department/org only).
    """

    title_tags: list[Tag] = field(default_factory=list)
    body_tags: list[Tag] = field(default_factory=list)
    excluded_categories: list[ExcludedCategory] = field(default_factory=list)

    @property
    def tags(self) -> list[Tag]:
        """Union of title + body tags, deterministically ordered (display)."""
        merged = dict.fromkeys([*self.title_tags, *self.body_tags])
        return sorted(merged, key=lambda t: t.value)

    @property
    def body_only_tags(self) -> list[Tag]:
        """Weak tags found only in the body, not the title (secondary signals)."""
        in_title = set(self.title_tags)
        return [t for t in self.body_tags if t not in in_title]

    @property
    def tag_values(self) -> list[str]:
        """Union tag enum values (for storage / API / display)."""
        return [t.value for t in self.tags]

    @property
    def title_tag_values(self) -> list[str]:
        return [t.value for t in self.title_tags]

    @property
    def body_tag_values(self) -> list[str]:
        return [t.value for t in self.body_tags]

    @property
    def has_title_tag(self) -> bool:
        """True iff the TITLE itself carries an in-scope domain tag.

        This is the *only* signal that clears the domain gate — a body-only tag
        (from bid-PDF boilerplate / portal detail text) can never pass a tender
        through on its own (see engineering_docs/08_PHASE2_PLAN.md, DECISIONS D22).
        """
        return bool(self.title_tags)

    @property
    def has_inscope_tag(self) -> bool:
        """Any tag at all (union) — for display/coverage, NOT for the gate."""
        return bool(self.tags)

    @property
    def has_strong_inscope_tag(self) -> bool:
        """Only a TITLE-derived strong tag may trigger the eligibility override."""
        return any(t in STRONG_INSCOPE_TAGS for t in self.title_tags)


def _haystack(*parts: str) -> str:
    """Build a normalized, padded, lower-cased search string.

    Padding with spaces lets keyword rules use word-boundary markers like
    ``" ai "`` reliably at string edges.
    """
    joined = " ".join(p for p in parts if p)
    collapsed = _WHITESPACE_RE.sub(" ", joined).strip().lower()
    return f" {collapsed} "


def _match_tags(haystack: str) -> list[Tag]:
    return [
        tag
        for tag, keywords in TAG_KEYWORDS.items()
        if any(kw in haystack for kw in keywords)
    ]


class Classifier:
    """Deterministic keyword classifier for domain tags and exclusions."""

    def classify(
        self,
        *,
        title: str,
        department: str = "",
        organisation: str = "",
        document_text: str = "",
    ) -> ClassificationResult:
        """Return tags (by source) and excluded categories for one tender.

        ``document_text`` is the fetched body, already stripped of portal
        boilerplate by the caller (Increment 2). It contributes *document* tags
        that broaden coverage (e.g. fixing GeM's truncated titles) but never
        affects exclusions or the strong-in-scope override. When empty, behavior
        collapses to the Increment 1 title-only classification.
        """
        meta_hay = _haystack(title, department, organisation)
        title_tags = _match_tags(meta_hay)

        # Exclusions are metadata-authoritative — the document body can neither
        # add nor remove an exclusion.
        excluded = [
            category
            for category, keywords in EXCLUSION_KEYWORDS.items()
            if any(kw in meta_hay for kw in keywords)
        ]

        body_tags: list[Tag] = []
        if document_text.strip():
            body_tags = _match_tags(_haystack(document_text))

        title_tags.sort(key=lambda t: t.value)
        body_tags.sort(key=lambda t: t.value)
        excluded.sort(key=lambda c: c.value)
        return ClassificationResult(
            title_tags=title_tags,
            body_tags=body_tags,
            excluded_categories=excluded,
        )
