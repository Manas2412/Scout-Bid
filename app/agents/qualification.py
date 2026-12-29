"""Qualification Agent — orchestrator only (Phase 2, downstream of dedup).

Iterates stored tenders and, for each, runs the deterministic spine:
classify → gate → score → persist a ``Qualification`` row. It performs no
crawling and, in Increment 1, no LLM/document work. A per-tender failure never
stops the run (mirrors the discovery agent's per-connector isolation). This is
the seam the LLM/document enrichment attaches to in Increment 2 — the orchestrator
interface does not change (see engineering_docs/08_PHASE2_PLAN.md §2, §4, §16).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.database.models import Qualification, Tender
from app.database.qualification_repository import QualificationRepository
from app.database.session import session_scope
from app.llm import prompts
from app.llm.base import LLMClient
from app.qualification.taxonomy import Tag, ValueBand, value_to_band
from app.qualification.weights import ScoreParameter
from app.schemas.qualification import QualificationReport, SourceQualStat
from app.services.classifier import ClassificationResult, Classifier
from app.services.document_fields import (
    parse_document_value,
    parse_emd,
    parse_location,
)
from app.services.document_ingest import (
    STATUS_OK,
    DocumentIngestor,
    clean_classification_text,
)
from app.services.eligibility import EligibilityGate, EligibilityResult
from app.services.llm_enrichment import Enrichment, LLMEnricher
from app.services.scoring import ScoreResult, ScoringEngine
from app.services.value_parser import parse_value_to_inr

logger = get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

SessionScopeFactory = Callable[[], AbstractContextManager[Session]]


class QualificationAgent:
    """Coordinates a single qualification run across all stored tenders."""

    def __init__(
        self,
        settings: Settings,
        *,
        classifier: Classifier | None = None,
        gate: EligibilityGate | None = None,
        scorer: ScoringEngine | None = None,
        clock: Callable[[], datetime] | None = None,
        session_scope_factory: SessionScopeFactory | None = None,
        document_ingestor: DocumentIngestor | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._settings = settings
        self._classifier = classifier or Classifier()
        self._gate = gate or EligibilityGate(settings.min_opportunity_value_inr)
        self._scorer = scorer or ScoringEngine()
        self._clock = clock or (lambda: datetime.now(IST))
        self._session_scope = session_scope_factory or session_scope
        self._document_ingestor = document_ingestor
        self._llm_client = llm_client
        self._enricher: LLMEnricher | None = None

    def _enrich(self) -> LLMEnricher:
        """Lazily build the enricher (default Bedrock client when LLM enabled)."""
        if self._enricher is None:
            client = self._llm_client
            if client is None and self._settings.llm_enabled:
                from app.llm.bedrock import BedrockLLMClient

                client = BedrockLLMClient(self._settings)
            self._enricher = LLMEnricher(client=client, settings=self._settings)
        return self._enricher

    def _run_enrichment(
        self,
        tender: Tender,
        classification: ClassificationResult,
        *,
        document_text: str,
        cleaned_text: str,
        listing_value: int | None,
        cached: dict | None,
    ) -> tuple[
        Enrichment, ClassificationResult, EligibilityResult, int | None, ValueBand, str
    ]:
        """Gate-aware LLM enrichment + value resolution.

        Returns ``(enrichment, merged, verdict, value_numeric, band, value_source)``.

        - Reuses a cached, successful enrichment (no LLM calls).
        - Tag disambiguation runs only for a non-excluded, untagged tender.
        - **Value** is resolved listing → document (rule) → LLM (value-assist,
          in-scope tenders only) → unknown, so the Financial sub-score computes
          when the document states a value even though the listing did not (D29).
        - Barriers + summary run only once the (post-disambiguation) tender
          clears the gate; gated tenders get a template summary and no LLM cost.
        """
        enricher = self._enrich()
        sig = enricher.signature(title=tender.title, document_text=document_text)
        doc_value, _ = parse_document_value(document_text)

        if enricher.cache_hit(cached, sig):
            enrichment = Enrichment.from_cache(cached)
            merged = _merge_llm_tags(classification, enrichment.llm_tags)
            value_numeric, source = _pick_value(
                listing_value, doc_value, enrichment.value_numeric
            )
            band = value_to_band(value_numeric)
            verdict = self._gate.evaluate(merged, value_numeric)
            return enrichment, merged, verdict, value_numeric, band, source

        ok = True
        llm_tags: list[str] = []
        if (
            enricher.active
            and not classification.excluded_categories
            and not classification.title_tags
        ):
            llm_tags, tag_ok = enricher.disambiguate_tags(
                title=tender.title, document_text=cleaned_text
            )
            ok = ok and tag_ok

        merged = _merge_llm_tags(classification, llm_tags)

        # Value-assist: only when the value is still unknown and the tender is
        # in-scope (has a title tag, not excluded) — keeps the extra LLM call off
        # goods/civil and off-domain tenders (cost control, mirrors D25).
        llm_value: int | None = None
        if (
            enricher.active
            and listing_value is None
            and doc_value is None
            and merged.title_tags
            and not classification.excluded_categories
        ):
            llm_value, value_ok = enricher.extract_estimated_value(
                document_text=document_text
            )
            ok = ok and value_ok

        value_numeric, source = _pick_value(listing_value, doc_value, llm_value)
        band = value_to_band(value_numeric)
        band_value = band.value
        verdict = self._gate.evaluate(merged, value_numeric)

        competition: float | None = None
        rationale = ""
        criteria: dict = {}
        summary = ""
        if enricher.active and verdict.passed:
            competition, rationale, criteria, comp_ok = enricher.extract_competition(
                document_text=document_text
            )
            summary, sum_ok = enricher.summarize(
                title=tender.title, tags=merged.title_tags, value_band=band_value
            )
            ok = ok and comp_ok and sum_ok
        if not summary:
            summary = enricher.template_summary(
                title=tender.title, tags=merged.title_tags, value_band=band_value
            )

        enrichment = Enrichment(
            llm_tags=llm_tags,
            competition_score=competition,
            competition_rationale=rationale,
            summary=summary,
            criteria=criteria,
            value_numeric=llm_value,
            signature=sig,
            ok=ok and enricher.active,
        )
        return enrichment, merged, verdict, value_numeric, band, source

    def _ingestor(self) -> DocumentIngestor:
        """Lazily build the default document ingestor (httpx fetcher).

        Constructed only when ingestion is enabled and none was injected, so
        importing the agent never pulls in a network client.
        """
        if self._document_ingestor is None:
            from app.services.document_ingest import HttpxDocumentFetcher

            self._document_ingestor = DocumentIngestor(
                fetcher=HttpxDocumentFetcher(self._settings),
                clock=self._clock,
                max_chars=self._settings.document_max_chars,
            )
        return self._document_ingestor

    @property
    def _model_version(self) -> str:
        version = (
            f"tag:{self._settings.tagging_model_version}"
            f"/score:{self._settings.scoring_model_version}"
        )
        if self._settings.llm_enabled:
            version += f"/llm:{prompts.PROMPT_VERSION}"
        return version

    def run(self, run_id: str | None = None) -> QualificationReport:
        """Qualify every stored tender and return the run report."""
        started = self._clock()
        run_id = run_id or started.isoformat()
        logger.info("qualification run started", extra={"run_id": run_id})

        stats: dict[str, SourceQualStat] = {}
        with self._session_scope() as session:
            repo = QualificationRepository(session)
            for tender in repo.iter_tenders():
                stat = stats.setdefault(
                    tender.source, SourceQualStat(source=tender.source)
                )
                self._qualify_one(tender, repo, stat)

        finished = self._clock()
        source_stats = list(stats.values())
        report = QualificationReport(
            run_id=run_id,
            started_at=started.isoformat(),
            finished_at=finished.isoformat(),
            duration_seconds=(finished - started).total_seconds(),
            status="completed",
            total_processed=sum(s.processed for s in source_stats),
            total_passed=sum(s.passed for s in source_stats),
            total_gated=sum(s.gated for s in source_stats),
            total_skipped=sum(s.skipped for s in source_stats),
            sources=source_stats,
        )
        self._log_summary(report)
        return report

    def _can_skip(
        self, tender: Tender, repo: QualificationRepository
    ) -> Qualification | None:
        """Return the cached qualification when re-processing would be a no-op.

        Idempotency (Increment 3, DECISIONS D28): a tender is skipped when it
        already has a qualification produced by the **current** ``model_version``
        from the **same** tender content (``content_hash``). When document
        enrichment is on, the skip additionally requires a successful (``ok``)
        cached document — so a tender whose document has not yet been extracted
        (``no_document`` / ``failed``) is still retried on a later run. A bumped
        model version or changed tender content both fall through to a full
        recompute.
        """
        if not tender.content_hash:
            return None
        existing = repo.get_qualification(tender.id)
        if existing is None:
            return None
        if existing.model_version != self._model_version:
            return None
        if existing.source_content_hash != tender.content_hash:
            return None
        if self._settings.document_ingest_enabled:
            doc = repo.get_tender_document(tender.id)
            if doc is None or doc.extraction_status != STATUS_OK:
                return None
        return existing

    def _qualify_one(
        self, tender: Tender, repo: QualificationRepository, stat: SourceQualStat
    ) -> None:
        """Classify, gate, score, and persist one tender; isolate failures."""
        stat.processed += 1

        # Idempotency fast-path: unchanged tender + unchanged model → no rework.
        cached = self._can_skip(tender, repo)
        if cached is not None:
            stat.skipped += 1
            if cached.eligibility_pass:
                stat.passed += 1
            else:
                stat.gated += 1
            return

        try:
            # Stage 1 — document enrichment (before classify/score). Isolated and
            # idempotent; yields document text only on a successful extraction.
            document_text = ""
            if self._settings.document_ingest_enabled:
                doc = self._ingestor().ingest(tender, repo)
                if doc.extraction_status == STATUS_OK:
                    document_text = doc.extracted_text

            # Stage 2 — classify. Boilerplate is stripped before matching so
            # portal chrome never yields false tags; the title stays authoritative
            # for exclusions and the strong-in-scope override (DECISIONS D21).
            cleaned_text = clean_classification_text(document_text)
            classification = self._classifier.classify(
                title=tender.title,
                department=tender.department,
                organisation=tender.organisation,
                document_text=cleaned_text,
            )
            listing_value = parse_value_to_inr(tender.estimated_value)

            # Stage 3 — LLM enrichment, gate-aware and cached (DECISIONS D24/D25):
            # excluded tenders never call the LLM; barriers + summary run only for
            # tenders that clear the gate. Also resolves the estimated value
            # (listing → document → LLM → unknown, D29) so the gate and Financial
            # sub-score see a document-derived value when the listing omits it.
            existing = repo.get_qualification(tender.id)
            (
                enrichment,
                classification,
                verdict,
                value_numeric,
                band,
                value_source,
            ) = self._run_enrichment(
                tender,
                classification,
                document_text=document_text,
                cleaned_text=cleaned_text,
                listing_value=listing_value,
                cached=existing.llm_cache if existing else None,
            )

            # Stage 4 — score. Title tags drive Strategic Fit; Financial is now
            # computable whenever the value was resolved (listing or document);
            # Competition comes from the LLM barrier extraction when passed.
            score = self._scorer.score(
                tags=classification.title_tags,
                value_band=band,
                value_source=value_source,
                competition=enrichment.competition_score,
                competition_rationale=enrichment.competition_rationale,
            )

            repo.upsert_qualification(
                tender.id,
                opportunity_id=f"{tender.source}:{tender.tender_id}",
                tags=classification.tag_values,
                title_tags=classification.title_tag_values,
                body_tags=classification.body_tag_values,
                value_numeric=value_numeric,
                value_band=band.value,
                value_source=value_source,
                # EMD/location parse from the FULL text (label-anchored, robust).
                emd=parse_emd(document_text),
                location=parse_location(document_text),
                eligibility_pass=verdict.passed,
                gate_reason=verdict.reason.value,
                suggested_decision=verdict.suggested_decision.value,
                summary=enrichment.summary,
                llm_cache=enrichment.to_cache(),
                model_version=self._model_version,
                source_content_hash=tender.content_hash,
                qualified_at=self._clock().isoformat(),
                **_score_columns(score),
            )
        except SQLAlchemyError as exc:
            stat.failed += 1
            stat.errors.append(str(exc))
            logger.error("qualification persist failed", extra={"error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001 - per-tender isolation is intentional
            stat.failed += 1
            stat.errors.append(str(exc))
            logger.error(
                "qualification failed",
                extra={"tender_id": tender.tender_id, "error": str(exc)},
                exc_info=True,
            )
            return

        if verdict.passed:
            stat.passed += 1
        else:
            stat.gated += 1

    def _log_summary(self, report: QualificationReport) -> None:
        logger.info(
            "qualification run completed",
            extra={
                "run_id": report.run_id,
                "duration_seconds": report.duration_seconds,
                "processed": report.total_processed,
                "passed": report.total_passed,
                "gated": report.total_gated,
                "skipped": report.total_skipped,
            },
        )


def _merge_llm_tags(
    classification: ClassificationResult, llm_tags: list[str]
) -> ClassificationResult:
    """Fold LLM-disambiguated tags into the authoritative TITLE tags.

    The LLM only runs when the rule tagger found no title tag, so this rescues
    genuinely in-scope tenders whose title uses unusual wording — the new tags
    are title-authoritative (they can clear the gate and drive Strategic Fit),
    consistent with DECISIONS D22.
    """
    if not llm_tags:
        return classification
    additions = [Tag(value) for value in llm_tags if value in {t.value for t in Tag}]
    merged = list(dict.fromkeys([*classification.title_tags, *additions]))
    return ClassificationResult(
        title_tags=sorted(merged, key=lambda t: t.value),
        body_tags=classification.body_tags,
        excluded_categories=classification.excluded_categories,
    )


def _pick_value(
    listing_value: int | None,
    doc_value: int | None,
    llm_value: int | None,
) -> tuple[int | None, str]:
    """Choose the estimated value by source precedence (D29).

    Listing (authoritative if published) → document rule-parse → LLM value-assist
    → unknown. Returns ``(value_numeric, source)``; ``source`` is one of
    ``listing`` / ``document`` / ``llm`` / ``unknown`` and is persisted for
    auditability so a document-derived value is never mistaken for a published one.
    """
    if listing_value is not None:
        return listing_value, "listing"
    if doc_value is not None:
        return doc_value, "document"
    if llm_value is not None:
        return llm_value, "llm"
    return None, "unknown"


def _score_columns(score: ScoreResult) -> dict[str, object]:
    """Map a ScoreResult onto the qualification score columns."""
    return {
        "strategic_fit_score": score.sub_score(ScoreParameter.STRATEGIC_FIT),
        "financial_score": score.sub_score(ScoreParameter.FINANCIAL),
        "competition_score": score.sub_score(ScoreParameter.COMPETITION),
        "qualification_match_score": score.sub_score(
            ScoreParameter.QUALIFICATION_MATCH
        ),
        "win_probability_score": score.sub_score(ScoreParameter.WIN_PROBABILITY),
        "provisional_score": score.provisional_score,
        "coverage_pct": score.coverage_pct,
        "score_breakdown": score.breakdown_as_dicts(),
    }
