"""LLM enrichment (Phase 2, Increment 2 part B).

Wraps the ``LLMClient`` to add three things to a tender's qualification, each
degrading gracefully to the deterministic path on any error (never hard-fails):

- **Tag disambiguation** — only when the rule tagger found no *title* tag AND the
  tender is not already excluded by category (a definitely-gated goods/civil
  tender is never sent to the LLM).
- **Eligibility-criteria extraction** — the tender's *specific* stated criteria
  (turnover figure, years of experience, similar-project count, named certs) →
  Competition sub-score, scored by stringency; null on boilerplate (DECISIONS
  D26). Run **only for tenders that clear the eligibility gate**.
- **Opportunity summary** — LLM text for gate-passers, else a template.

This makes enrichment **gate-aware** (DECISIONS D25): the agent orchestrates the
primitives around its own gate so a qualify run makes roughly one LLM interaction
per surviving opportunity instead of one per crawled tender.

Outputs are cached on the qualification row with a signature = ``PROMPT_VERSION``
+ a content hash; a re-run reuses the cache and does not re-call the LLM unless
the prompt version or the tender content changed. Qualification Match and Win
Probability stay deferred (never touched here).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm import prompts
from app.llm.base import LLMClient
from app.qualification.taxonomy import Tag

logger = get_logger(__name__)

_VALID_TAGS = {t.value for t in Tag}
_DOC_EXCERPT_CHARS = 6000


@dataclass
class Enrichment:
    """Cached enrichment for one tender (from the LLM or a fallback)."""

    llm_tags: list[str] = field(default_factory=list)
    competition_score: float | None = None
    competition_rationale: str = ""
    summary: str = ""
    criteria: dict[str, Any] = field(default_factory=dict)
    # LLM-recovered estimated value in whole rupees (the value-assist fallback,
    # D29). ``None`` when the LLM was not called or found no value. Cached so a
    # re-run does not re-call unless the prompt version or document changed.
    value_numeric: int | None = None
    signature: str = ""
    ok: bool = False  # True when the enrichment is complete → cacheable

    def to_cache(self) -> dict[str, Any]:
        return {
            "signature": self.signature,
            "ok": self.ok,
            "llm_tags": self.llm_tags,
            "competition_score": self.competition_score,
            "competition_rationale": self.competition_rationale,
            "summary": self.summary,
            "criteria": self.criteria,
            "value_numeric": self.value_numeric,
        }

    @classmethod
    def from_cache(cls, data: dict[str, Any]) -> Enrichment:
        return cls(
            llm_tags=list(data.get("llm_tags") or []),
            competition_score=data.get("competition_score"),
            competition_rationale=data.get("competition_rationale", ""),
            summary=data.get("summary", ""),
            criteria=dict(data.get("criteria") or {}),
            value_numeric=data.get("value_numeric"),
            signature=data.get("signature", ""),
            ok=bool(data.get("ok")),
        )


class LLMEnricher:
    """Gate-aware LLM primitives with caching and safe fallback."""

    def __init__(self, *, client: LLMClient | None, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    @property
    def active(self) -> bool:
        """True when the LLM should be used (kill switch on + client present)."""
        return bool(self._settings.llm_enabled and self._client is not None)

    def signature(self, *, title: str, document_text: str) -> str:
        raw = f"{prompts.PROMPT_VERSION}|{title}|{document_text}".encode()
        return f"{prompts.PROMPT_VERSION}:{hashlib.sha256(raw).hexdigest()[:16]}"

    def cache_hit(self, cached: dict[str, Any] | None, signature: str) -> bool:
        return bool(
            cached and cached.get("signature") == signature and cached.get("ok")
        )

    def template_summary(self, *, title: str, tags: list[Tag], value_band: str) -> str:
        return prompts.template_summary(
            title=title, tags=[t.value for t in tags], value_band=value_band
        )

    # --- individual LLM tasks (each isolated; returns (value, ok)) -------- #

    def disambiguate_tags(
        self, *, title: str, document_text: str
    ) -> tuple[list[str], bool]:
        """Return controlled tags the LLM assigns from the title (rescue path)."""
        try:
            raw = self._complete(
                prompts.tag_disambiguation_prompt(
                    title=title, body_excerpt=document_text[:_DOC_EXCERPT_CHARS]
                )
            )
        except Exception as exc:  # noqa: BLE001 - isolate, keep rule tags
            logger.warning("llm tag disambiguation failed", extra={"error": str(exc)})
            return [], False
        data = _parse_json(raw)
        tags = data.get("tags") if isinstance(data, dict) else None
        if not isinstance(tags, list):
            return [], True
        return list(dict.fromkeys(t for t in tags if t in _VALID_TAGS)), True

    def extract_competition(
        self, *, document_text: str
    ) -> tuple[float | None, str, dict[str, Any], bool]:
        """Extract THIS tender's specific eligibility criteria → Competition.

        Returns ``(score, rationale, criteria, ok)``. ``score`` is ``None``
        (insufficient-data) whenever the document has no document text or the
        model finds no tender-specific criteria — uniform boilerplate must never
        produce a score (DECISIONS D26).
        """
        if not document_text.strip():
            return None, "", {}, True
        try:
            raw = self._complete(
                prompts.eligibility_criteria_prompt(
                    document_excerpt=document_text[:_DOC_EXCERPT_CHARS]
                )
            )
        except Exception as exc:  # noqa: BLE001 - isolate; Competition stays null
            logger.warning(
                "llm eligibility extraction failed", extra={"error": str(exc)}
            )
            return None, "", {}, False
        data = _parse_json(raw)
        if not isinstance(data, dict):
            return None, "", {}, True
        criteria = {
            "has_specific_criteria": bool(data.get("has_specific_criteria")),
            "min_annual_turnover_inr": _as_int(data.get("min_annual_turnover_inr")),
            "min_experience_years": _as_int(data.get("min_experience_years")),
            "similar_projects_required": _as_int(data.get("similar_projects_required")),
            "certifications": [
                c.strip()
                for c in (data.get("certifications") or [])
                if isinstance(c, str) and c.strip()
            ],
        }
        comp, reason = _competition_from_criteria(criteria)
        return comp, reason, criteria, True

    def extract_estimated_value(self, *, document_text: str) -> tuple[int | None, bool]:
        """Recover the tender's estimated value from the document (value-assist).

        The rule parser's fallback (D29): returns ``(value_numeric, ok)`` in whole
        rupees, or ``(None, True)`` when the document is empty or states no headline
        value — an unpublished value is never fabricated. ``ok`` is ``False`` only
        on an LLM error, so the caller can degrade to "unknown" cleanly.
        """
        if not document_text.strip():
            return None, True
        try:
            raw = self._complete(
                prompts.estimated_value_prompt(
                    document_excerpt=document_text[:_DOC_EXCERPT_CHARS]
                )
            )
        except Exception as exc:  # noqa: BLE001 - isolate; value stays unknown
            logger.warning("llm value extraction failed", extra={"error": str(exc)})
            return None, False
        data = _parse_json(raw)
        if not isinstance(data, dict):
            return None, True
        value = _as_int(data.get("estimated_value_inr"))
        if value is None or value <= 0:
            return None, True
        return value, True

    def summarize(
        self, *, title: str, tags: list[Tag], value_band: str
    ) -> tuple[str, bool]:
        """Return a short LLM summary (gate-passers only)."""
        try:
            raw = self._complete(
                prompts.summary_prompt(
                    title=title, tags=[t.value for t in tags], value_band=value_band
                )
            )
        except Exception as exc:  # noqa: BLE001 - isolate; caller uses template
            logger.warning("llm summary failed", extra={"error": str(exc)})
            return "", False
        return " ".join(raw.split()).strip()[:1000], True

    def _complete(self, prompt: str) -> str:
        assert self._client is not None  # guarded by caller via ``active``
        return self._client.complete(
            prompt,
            max_tokens=self._settings.llm_max_tokens,
            temperature=self._settings.llm_temperature,
        )


_ONE_CRORE = 10_000_000


def _competition_from_criteria(
    criteria: dict[str, Any],
) -> tuple[float | None, str]:
    """Score Competition from the *stringency* of specific stated criteria.

    Higher turnover / experience / project count / named certifications favour a
    large firm → higher score. Returns ``(None, "")`` when no concrete criterion
    was extracted, so uniform boilerplate yields insufficient-data rather than a
    default score (DECISIONS D26). The rationale cites the specifics extracted.
    """
    specifics: list[str] = []
    score = 0.0

    turnover = criteria.get("min_annual_turnover_inr")
    if isinstance(turnover, int) and turnover > 0:
        crore = turnover / _ONE_CRORE
        score += 30 if crore >= 100 else 24 if crore >= 50 else 16 if crore >= 10 else 8
        specifics.append(f"turnover ≥ {_fmt_inr(turnover)}")

    years = criteria.get("min_experience_years")
    if isinstance(years, int) and years > 0:
        score += 25 if years >= 7 else 18 if years >= 5 else 12 if years >= 3 else 6
        specifics.append(f"{years} yrs experience")

    projects = criteria.get("similar_projects_required")
    if isinstance(projects, int) and projects > 0:
        score += 25 if projects >= 5 else 18 if projects >= 3 else 10
        specifics.append(f"{projects} similar projects")

    certs = criteria.get("certifications") or []
    if certs:
        score += 20 if len(certs) >= 2 else 12
        specifics.append(", ".join(certs))

    if not specifics:
        return None, ""
    return min(100.0, score), "eligibility: " + "; ".join(specifics)


def _as_int(value: Any) -> int | None:
    """Coerce an LLM value to a positive int, else ``None`` (tolerates strings)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        digits = "".join(ch for ch in value if ch.isdigit())
        return int(digits) if digits else None
    return None


def _fmt_inr(rupees: int) -> str:
    """Format whole rupees as a compact ₹ Cr / ₹ L string."""
    crore = rupees / _ONE_CRORE
    if crore >= 1:
        return f"₹{crore:g} Cr"
    lakh = rupees / 100_000
    return f"₹{lakh:g} L"


def _parse_json(text: str) -> Any:
    """Parse a JSON object out of an LLM response, tolerating surrounding prose."""
    text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None
