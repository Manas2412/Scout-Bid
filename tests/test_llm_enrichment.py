"""Tests for gate-aware LLM enrichment (Increment 2 part B).

Bedrock is never called in CI: every test injects a fake ``LLMClient``. Covers
the enricher primitives (tag disambiguation, entry-barrier → Competition,
summary, error isolation) and the agent's gate-aware orchestration — excluded
tenders make zero LLM calls; only gate-passers get barriers + summary; caching
prevents re-calls; Qualification Match / Win Probability stay deferred.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agents.qualification import QualificationAgent
from app.core.config import Settings
from app.database.models import Tender
from app.database.qualification_repository import QualificationRepository
from app.llm import prompts
from app.qualification.taxonomy import Tag, ValueBand
from app.qualification.weights import ScoreParameter
from app.services.document_ingest import DocumentIngestor
from app.services.llm_enrichment import LLMEnricher
from app.services.scoring import ScoringEngine
from sqlalchemy.orm import Session

IST = timezone(timedelta(hours=5, minutes=30))
FIXED_NOW = datetime(2026, 8, 1, 9, 0, tzinfo=IST)
FIXTURE_PDF = Path(__file__).parent / "fixtures" / "documents" / "sample_tender.pdf"

_TAGS_JSON = '{"tags": ["Cybersecurity", "NotAValidTag"]}'
# Specific, tender-stated eligibility criteria.
_CRITERIA_JSON = (
    '{"has_specific_criteria": true, "min_annual_turnover_inr": 500000000, '
    '"min_experience_years": 5, "similar_projects_required": 3, '
    '"certifications": ["CMMI Level 5"]}'
)
# turnover 50Cr(24) + 5yrs(18) + 3 projects(18) + 1 cert(12) = 72
_CRITERIA_SCORE = 72.0
# Boilerplate-only: no tender-specific criteria.
_BOILERPLATE_JSON = (
    '{"has_specific_criteria": false, "min_annual_turnover_inr": null, '
    '"min_experience_years": null, "similar_projects_required": null, '
    '"certifications": []}'
)
_SUMMARY_TEXT = "A SOC monitoring engagement for a central agency. ISO 27001 required."


_VALUE_JSON = '{"estimated_value_inr": 30000000}'  # ₹3 Cr


class FakeLLM:
    """Dispatches canned responses by prompt type; counts calls."""

    def __init__(
        self,
        criteria_json: str = _CRITERIA_JSON,
        value_json: str = _VALUE_JSON,
    ) -> None:
        self.calls = 0
        self.prompts: list[str] = []
        self._criteria_json = criteria_json
        self._value_json = value_json

    def complete(self, prompt: str, *, max_tokens: int, temperature: float) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        low = prompt.lower()
        if "estimated_value_inr" in prompt:
            return self._value_json
        if "eligibility" in low or "min_annual_turnover_inr" in prompt:
            return self._criteria_json
        if "controlled tags" in low or '"tags"' in prompt:
            return "Here you go: " + _TAGS_JSON
        return _SUMMARY_TEXT


class BoomLLM:
    def complete(self, prompt: str, *, max_tokens: int, temperature: float) -> str:
        raise RuntimeError("bedrock unavailable")


def _enabled() -> Settings:
    return Settings(llm_enabled=True)


# --- enricher primitives ------------------------------------------------- #


def test_disambiguate_filters_to_controlled_tags() -> None:
    tags, ok = LLMEnricher(client=FakeLLM(), settings=_enabled()).disambiguate_tags(
        title="SOC monitoring", document_text="context"
    )
    assert tags == ["Cybersecurity"]  # invalid tag dropped
    assert ok is True


def test_disambiguate_isolates_error() -> None:
    tags, ok = LLMEnricher(client=BoomLLM(), settings=_enabled()).disambiguate_tags(
        title="X", document_text="y"
    )
    assert tags == [] and ok is False


def test_extract_competition_from_specific_criteria() -> None:
    comp, reason, criteria, ok = LLMEnricher(
        client=FakeLLM(), settings=_enabled()
    ).extract_competition(
        document_text="Bidder must have Rs 50 Cr turnover, 5 yrs exp, 3 similar works."
    )
    assert ok is True
    assert comp == _CRITERIA_SCORE  # scored from the stringency of the criteria
    # rationale cites the specific extracted figures for reviewer verification
    assert "₹50 Cr" in reason
    assert "5 yrs experience" in reason
    assert "3 similar projects" in reason
    assert "CMMI Level 5" in reason
    assert criteria["min_annual_turnover_inr"] == 500_000_000


def test_extract_competition_boilerplate_returns_null() -> None:
    comp, reason, _c, ok = LLMEnricher(
        client=FakeLLM(criteria_json=_BOILERPLATE_JSON), settings=_enabled()
    ).extract_competition(
        document_text="Standard GeM terms & conditions apply. Bid via the portal."
    )
    assert ok is True
    assert comp is None  # boilerplate → insufficient-data, no default score
    assert reason == ""


def test_extract_competition_no_document() -> None:
    comp, _reason, _b, ok = LLMEnricher(
        client=FakeLLM(), settings=_enabled()
    ).extract_competition(document_text="")
    assert comp is None and ok is True  # nothing to do, not an error


def test_extract_competition_isolates_error() -> None:
    comp, _r, _b, ok = LLMEnricher(
        client=BoomLLM(), settings=_enabled()
    ).extract_competition(document_text="doc")
    assert comp is None and ok is False


def test_summarize_and_template() -> None:
    enr = LLMEnricher(client=FakeLLM(), settings=_enabled())
    text, ok = enr.summarize(title="T", tags=[Tag.CYBERSECURITY], value_band="10Cr+")
    assert ok is True and "SOC monitoring" in text
    tmpl = enr.template_summary(
        title="Cyber Audit", tags=[Tag.CYBERSECURITY], value_band="unknown"
    )
    assert tmpl.startswith("Cyber Audit")


def test_active_reflects_kill_switch_and_client() -> None:
    assert LLMEnricher(client=FakeLLM(), settings=_enabled()).active is True
    assert LLMEnricher(client=None, settings=_enabled()).active is False
    assert (
        LLMEnricher(client=FakeLLM(), settings=Settings(llm_enabled=False)).active
        is False
    )


# --- scoring: Competition lifts coverage --------------------------------- #


def test_competition_lifts_coverage_to_60() -> None:
    result = ScoringEngine().score(
        tags=[Tag.CYBERSECURITY],
        value_band=ValueBand.TEN_CR_PLUS,
        competition=80.0,
        competition_rationale="barriers",
    )
    assert result.coverage_pct == 60  # 30 + 20 + 10
    assert result.sub_score(ScoreParameter.COMPETITION) == 80.0
    # Deferred parameters are still NULL — never fabricated.
    assert result.sub_score(ScoreParameter.QUALIFICATION_MATCH) is None
    assert result.sub_score(ScoreParameter.WIN_PROBABILITY) is None


# --- agent: gate-aware orchestration ------------------------------------- #


class _Fetcher:
    def fetch(self, url: str, *, source: str) -> bytes:
        return FIXTURE_PDF.read_bytes()


def _agent(session: Session, llm) -> QualificationAgent:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    return QualificationAgent(
        _enabled(),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(fetcher=_Fetcher(), clock=lambda: FIXED_NOW),
        llm_client=llm,
    )


def _add(session: Session, *, title: str, value: str = "12 Crore") -> Tender:
    t = Tender(
        source="GeM",
        tender_id="G-1",
        title=title,
        department="IT",
        organisation="CAPF",
        estimated_value=value,
        published_date="2026-07-20",
        last_updated="2026-07-20",
        tender_url="https://bidplus.gem.gov.in/showbidDocument/1",
        document_url="",
        content_hash="h",
        last_seen="2026-08-01T08:00:00+05:30",
    )
    session.add(t)
    session.commit()
    return t


class _HtmlFetcher:
    """Serves a fixed HTML body so a test controls the extracted document text."""

    def __init__(self, html: str) -> None:
        self._data = html.encode("utf-8")

    def fetch(self, url: str, *, source: str) -> bytes:
        return self._data


def _agent_with_doc(session: Session, llm, html: str) -> QualificationAgent:
    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    return QualificationAgent(
        _enabled(),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(
            fetcher=_HtmlFetcher(html), clock=lambda: FIXED_NOW
        ),
        llm_client=llm,
    )


# --- value resolution: listing → document → LLM → unknown (D29) ----------- #

_CYBER = "Cyber Security Audit and SOC Services"


def test_value_from_document_rule_populates_financial(session: Session) -> None:
    # Listing has no value; the document states one → rule parser recovers it,
    # Financial computes, and the source is recorded as ``document``.
    _add(session, title=_CYBER, value="")
    html = f"<html><body>Scope of work. Estimated Value of the work: Rs. 3,00,00,000. {_CYBER}.</body></html>"  # noqa: E501
    llm = FakeLLM()
    _agent_with_doc(session, llm, html).run()

    qual = QualificationRepository(session).get_qualification(1)
    assert qual is not None
    assert qual.value_numeric == 30_000_000  # ₹3 Cr from the document
    assert qual.value_band == "1-5Cr"
    assert qual.value_source == "document"
    assert qual.financial_score == 60.0  # band 1-5Cr → 60
    assert qual.coverage_pct == 60  # strategic + financial + competition
    # Rule parser found it → the LLM value prompt is never issued.
    assert not any("estimated_value_inr" in c for c in llm.prompts)


def test_llm_value_assist_on_rule_miss(session: Session) -> None:
    # Listing empty and the document states no *labelled* value → the LLM
    # value-assist fallback runs and its figure is used (source ``llm``).
    _add(session, title=_CYBER, value="")
    html = f"<html><body>{_CYBER}. SOC monitoring, ISO 27001 required. Submit online.</body></html>"  # noqa: E501
    llm = FakeLLM()  # value prompt → ₹3 Cr
    _agent_with_doc(session, llm, html).run()

    qual = QualificationRepository(session).get_qualification(1)
    assert qual is not None
    assert qual.value_numeric == 30_000_000
    assert qual.value_source == "llm"
    assert qual.financial_score == 60.0


def test_no_value_anywhere_stays_unknown(session: Session) -> None:
    # Listing empty, no labelled value, and the LLM returns null → value is left
    # unknown and Financial stays insufficient-data. Never fabricated.
    _add(session, title=_CYBER, value="")
    html = f"<html><body>{_CYBER}. Scope of monitoring. Bid via the portal.</body></html>"  # noqa: E501
    llm = FakeLLM(value_json='{"estimated_value_inr": null}')
    _agent_with_doc(session, llm, html).run()

    qual = QualificationRepository(session).get_qualification(1)
    assert qual is not None
    assert qual.value_numeric is None
    assert qual.value_band == "unknown"
    assert qual.value_source == "unknown"
    assert qual.financial_score is None  # insufficient-data, not 0


def test_listing_value_wins_and_skips_value_llm(session: Session) -> None:
    # A published listing value is authoritative: no document/LLM value lookup.
    _add(session, title=_CYBER, value="12 Crore")
    html = f"<html><body>{_CYBER}. Estimated Value: Rs. 3,00,00,000.</body></html>"
    llm = FakeLLM()
    _agent_with_doc(session, llm, html).run()

    qual = QualificationRepository(session).get_qualification(1)
    assert qual is not None
    assert qual.value_numeric == 120_000_000  # the listing's ₹12 Cr, not ₹3 Cr
    assert qual.value_source == "listing"
    assert not any("estimated_value_inr" in c for c in llm.prompts)


def test_pursue_pipeline_value_reflects_document_value(session: Session) -> None:
    # End-to-end: a document-derived value flows into the Executive pipeline value
    # once the opportunity is marked Pursue.
    tender = _add(session, title=_CYBER, value="")
    html = f"<html><body>{_CYBER}. Estimated Value of work: Rs. 3,00,00,000.</body></html>"  # noqa: E501
    _agent_with_doc(session, FakeLLM(), html).run()

    repo = QualificationRepository(session)
    repo.add_review(
        tender.id,
        decision="Pursue",
        reason_codes=["large_value"],
        remarks="",
        reviewer="MS",
        reviewed_at=FIXED_NOW.isoformat(),
        qualification_snapshot={},
    )
    session.commit()

    agg = repo.portfolio_summary(now_iso=FIXED_NOW.isoformat())
    assert agg.pursue_count == 1
    assert agg.pipeline_value_pursue == 30_000_000  # from the document, not ₹0


def test_excluded_tender_makes_zero_llm_calls(session: Session) -> None:
    tender = _add(session, title="SUPPLY OF ANHYDROUS AMMONIA", value="50 Crore")
    llm = FakeLLM()
    _agent(session, llm).run()

    assert llm.calls == 0  # gate-aware: definitely-gated tender never hits the LLM
    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.eligibility_pass is False
    assert qual.gate_reason == "excluded_category"
    assert qual.summary.startswith("SUPPLY OF ANHYDROUS AMMONIA")  # template


def test_passing_tender_scored_from_criteria(session: Session) -> None:
    tender = _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()
    _agent(session, llm).run()

    # Rule title tag present → no disambiguation; passes → criteria + summary = 2.
    assert llm.calls == 2
    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.eligibility_pass is True
    assert qual.competition_score == _CRITERIA_SCORE  # from the tender's criteria
    assert qual.coverage_pct == 60
    assert qual.qualification_match_score is None  # still deferred
    assert qual.win_probability_score is None
    assert qual.summary == _SUMMARY_TEXT  # LLM summary, not the template
    assert f"llm:{prompts.PROMPT_VERSION}" in qual.model_version


def test_competition_null_when_extraction_not_ok(session: Session) -> None:
    # A corrupt PDF → extraction_status != ok → no document text → Competition null.
    class _BadPdfFetcher:
        def fetch(self, url: str, *, source: str) -> bytes:
            return b"%PDF-1.4 broken not really a pdf"

    tender = _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()

    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    QualificationAgent(
        _enabled(),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(
            fetcher=_BadPdfFetcher(), clock=lambda: FIXED_NOW
        ),
        llm_client=llm,
    ).run()

    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.eligibility_pass is True
    assert qual.competition_score is None  # never scored without a usable document
    assert qual.coverage_pct == 50  # strategic + financial only


def test_llm_rescues_untagged_then_enriches(session: Session) -> None:
    tender = _add(session, title="Engagement of Agency for Central Monitoring")
    llm = FakeLLM()
    _agent(session, llm).run()

    # Disambiguation (1) rescues it → passes → criteria + summary (2) = 3.
    assert llm.calls == 3
    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert "Cybersecurity" in qual.title_tags
    assert qual.eligibility_pass is True
    assert qual.competition_score == _CRITERIA_SCORE


def test_rerun_uses_cache_no_recall(session: Session) -> None:
    _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()
    _agent(session, llm).run()
    after_first = llm.calls
    assert after_first > 0

    _agent(session, llm).run()  # same content + prompt version → cache hit
    assert llm.calls == after_first


def test_rerun_skips_unchanged_tender(session: Session) -> None:
    # Idempotency (D28): an unchanged tender under the same model_version is a
    # no-op on re-run — reported as skipped, still counted as passed, no rework.
    _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()
    r1 = _agent(session, llm).run()
    assert r1.total_skipped == 0
    calls_after_first = llm.calls

    r2 = _agent(session, llm).run()
    assert r2.total_skipped == 1
    assert r2.total_passed == 1  # the report still reflects the pipeline state
    assert llm.calls == calls_after_first  # no LLM rework


def test_changed_content_hash_recomputes(session: Session) -> None:
    tender = _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()
    _agent(session, llm).run()

    tender.content_hash = "changed"  # a re-crawl altered the tender
    session.commit()
    r = _agent(session, llm).run()
    assert r.total_skipped == 0  # changed content → full recompute


def test_model_version_bump_recomputes(session: Session) -> None:
    _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()
    _agent(session, llm).run()

    # A different scoring model version changes model_version → no skip.
    bumped = Settings(llm_enabled=True, scoring_model_version="provisional-v2")

    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    agent = QualificationAgent(
        bumped,
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(fetcher=_Fetcher(), clock=lambda: FIXED_NOW),
        llm_client=llm,
    )
    r = agent.run()
    assert r.total_skipped == 0


def test_stale_prompt_version_cache_is_invalidated(session: Session) -> None:
    """A cache written under an old prompt version must NOT be reused.

    Regression for the Increment 2b bug: the competition prompt changed but the
    cache signature (keyed on PROMPT_VERSION) was left unbumped, so stale generic
    ``competition=100`` rows kept being served. The signature check must reject
    any entry whose version prefix differs from the current one and recompute.
    """
    tender = _add(session, title="Cyber Security Audit and SOC Services")
    repo = QualificationRepository(session)

    # First run populates a real cache under the CURRENT prompt version.
    llm = FakeLLM()
    _agent(session, llm).run()
    qual = repo.get_qualification(tender.id)
    assert qual is not None
    fresh_cache = dict(qual.llm_cache)
    assert fresh_cache["signature"].startswith(f"{prompts.PROMPT_VERSION}:")

    # Simulate the stale state: same content, but written under an OLD version
    # with the old generic competition result. ok=True so it *would* be a hit if
    # the version were ignored.
    stale = dict(fresh_cache)
    stale["signature"] = "bedrock-v1:" + fresh_cache["signature"].split(":", 1)[1]
    stale["competition_score"] = 100.0
    stale["competition_rationale"] = (
        "high turnover threshold, heavy experience requirement, citations "
        "demanded, specialized certifications"
    )
    repo.upsert_qualification(
        tender.id,
        opportunity_id=qual.opportunity_id,
        tags=list(qual.tags),
        title_tags=list(qual.title_tags),
        body_tags=list(qual.body_tags),
        value_numeric=qual.value_numeric,
        value_band=qual.value_band,
        emd=qual.emd,
        location=qual.location,
        eligibility_pass=qual.eligibility_pass,
        gate_reason=qual.gate_reason,
        suggested_decision=qual.suggested_decision,
        summary=qual.summary,
        llm_cache=stale,
        model_version="tag:rules-v1/score:provisional-v1/llm:bedrock-v1",
        qualified_at=qual.qualified_at,
        competition_score=100.0,
        strategic_fit_score=qual.strategic_fit_score,
        financial_score=qual.financial_score,
        qualification_match_score=qual.qualification_match_score,
        win_probability_score=qual.win_probability_score,
        provisional_score=qual.provisional_score,
        coverage_pct=qual.coverage_pct,
        score_breakdown=qual.score_breakdown,
    )

    # Re-run under the current version: the stale entry must be rejected.
    llm2 = FakeLLM()
    _agent(session, llm2).run()
    assert llm2.calls > 0  # recomputed, not served from the stale cache

    requal = repo.get_qualification(tender.id)
    assert requal is not None
    assert requal.competition_score == _CRITERIA_SCORE  # new specific-criteria score
    assert "eligibility:" in requal.llm_cache["competition_rationale"]
    assert "specialized certifications" not in requal.llm_cache["competition_rationale"]
    assert requal.llm_cache["signature"].startswith(f"{prompts.PROMPT_VERSION}:")
    assert f"llm:{prompts.PROMPT_VERSION}" in requal.model_version


def test_kill_switch_makes_no_calls(session: Session) -> None:
    tender = _add(session, title="Cyber Security Audit and SOC Services")
    llm = FakeLLM()

    @contextmanager
    def scope() -> Iterator[Session]:
        yield session
        session.commit()

    QualificationAgent(
        Settings(llm_enabled=False),
        clock=lambda: FIXED_NOW,
        session_scope_factory=scope,
        document_ingestor=DocumentIngestor(fetcher=_Fetcher(), clock=lambda: FIXED_NOW),
        llm_client=llm,
    ).run()

    assert llm.calls == 0
    qual = QualificationRepository(session).get_qualification(tender.id)
    assert qual is not None
    assert qual.competition_score is None  # no LLM → Competition stays null
    assert qual.summary.startswith("Cyber Security Audit")  # template
