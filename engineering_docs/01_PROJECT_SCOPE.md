# 01 — Project Scope

**Project:** AI-Powered Bid Discovery Agent
**Phase:** 1 (POC)
**Version:** 0.1

## Objective

Build a production-quality Proof of Concept that automatically monitors selected government procurement portals, identifies newly published or updated tenders, extracts standardized metadata, and presents opportunities through a simple dashboard.

This phase validates **automated tender discovery only** — not bid qualification.

## Supported Sources

| Source | Description |
|--------|-------------|
| GeM    | Government e-Marketplace |
| CPPP   | Central Public Procurement Portal |

## In Scope

- Crawl configured sources (GeM, CPPP)
- Detect newly published tenders
- Detect updated tenders (corrigenda/changes)
- Download tender metadata
- Normalize all tenders into one common schema
- Store tenders locally (SQLite)
- Prevent duplicate ingestion
- Minimal web dashboard
- Manual refresh trigger (UI button / `POST /api/v1/refresh`)

> **Phase 1 runs fully locally.** The only available AWS service is Bedrock, and
> it is **not used in Phase 1**. No scheduler is built — discovery is triggered
> manually. See `DECISIONS.md` (D2, D3). A scheduled daily sync is deferred to
> Phase 2 behind the existing `TriggerService` seam.

## Out of Scope (Do NOT Implement)

- Bid qualification engine
- Bid scoring / win probability
- Recommendation engine
- Human feedback learning loop
- RAG / vector database
- Bedrock classification / LLM reasoning
- LangGraph agents
- Authentication / multi-user support
- Multi-tenancy

Architecture must remain extensible so these can be plugged in during Phase 2.

## Success Criteria

The POC is successful if:

1. New tenders are automatically discovered.
2. Updated tenders (corrigenda) are detected.
3. Duplicate tender entries are never created.
4. Data from multiple websites is normalized into one schema.
5. Users can view discovered opportunities in a web UI.

## AI Usage Policy

- Phase 1 uses **no LLM** for crawling or extraction. Crawling is deterministic.
- Optional: LLM summarization only if explicitly requested.
- Future (Phase 2): Claude Sonnet via Amazon Bedrock for tender summary, classification, and qualification.

## Phase 2 Preview (For Context Only — Not to Be Built)

Qualification Agent, Bedrock integration, LangGraph orchestration, human review workflow, recommendation engine, and scoring.
