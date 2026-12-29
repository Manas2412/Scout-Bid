# 02 — Architecture

> **Phase 1 is fully local and scheduler-free.** Runs are triggered manually
> (UI button / `POST /api/v1/refresh`) via `TriggerService`. The only available
> AWS service is Bedrock and it is **not used in Phase 1**. See `DECISIONS.md`.

## High-Level Flow

```
Manual Trigger (UI / POST /refresh)  ──►  TriggerService  (single-run lock)
    │
    ▼
Discovery Agent  (orchestrator only)
    │
    ▼
ConnectorRegistry ──► Source Connector (GeM | CPPP)   [mode: mock | replay | live]
    │                      │
    │                      ▼
    │                 Parser (gem_parser | cppp_parser)   → raw dicts
    ▼
Normalizer  →  Standard JSON (Pydantic)
    │
    ▼
Deduplication Engine  (content hash; insert / update / ignore)
    │
    ▼
SQLite (via SQLAlchemy, through TenderRepository)
    │
    ▼
Dashboard (FastAPI + React)
```

*A scheduler (cron/EventBridge) is a Phase-2 addition that would call the same
`TriggerService.start()` / `run_pipeline()` — no change to agent or connectors.*

## Components

### Trigger (Phase 1: manual only)
`TriggerService` is the single entrypoint that starts a run. It acquires a
single-run lock (`RunTracker`) so a second concurrent trigger returns `409`, and
runs the pipeline in a FastAPI background task. **No scheduler in Phase 1.**
Future: a cron/EventBridge scheduler calls this same service unchanged.

### Discovery Agent (`app/agents/discovery.py`)
Orchestrator only. Responsibilities: visit configured sources via their connectors, collect tender links, invoke extraction and normalization, hand results to deduplication, produce a run report. It performs **no parsing and no AI reasoning**.

### Source Connectors (`app/connectors/`)
One independent connector per portal: `GemConnector` (`gem.py`), `CpppConnector` (`cppp.py`).

Rules:

- Every connector exposes the same interface: `crawl()`, `extract()`, `normalize()`.
- No connector knows about another connector.
- Every connector returns the Standard Tender Schema (see `05_JSON_SCHEMA.md`) — no custom schemas.
- Crawling uses Playwright first; BeautifulSoup as fallback; Selenium only if Playwright cannot support the site.
- URLs come from environment variables, never hardcoded.
- Connectors self-register with `ConnectorRegistry`; the agent never names a concrete connector.
- HTML/JSON structure lives in `app/parsers/` (one parser per source), separate from fetching.
- Every connector supports three modes: `mock` (inline canned records, default), `replay` (saved fixtures through the real parser), `live` (Playwright). Set via `CONNECTOR_MODE`.
- GeM is an AJAX SPA → live mode intercepts its JSON payload; CPPP is server-rendered HTML → Playwright fetch + BeautifulSoup parse.

### Metadata Extractor / Normalizer (`app/services/metadata.py`)
Converts raw connector output into the Standard Tender Schema, validated by Pydantic. Handles date parsing, whitespace cleanup, and field mapping per source.

### Deduplication Engine (`app/services/deduplication.py`)
Decides insert / update / ignore. See "Duplicate Detection" below. This is the most important logic in the system.

### Database Layer (`app/database/`)
`models.py` — SQLAlchemy models. `repository.py` — `TenderRepository` with all data access. SQLite for POC; the repository abstraction must make a later PostgreSQL swap trivial.

### API (`app/api/routes.py`)
FastAPI routes. No business logic in routes — they call services only.

### UI (`app/ui/`)
React + Vite + TailwindCSS. See `06_UI_GUIDELINES.md`.

## Duplicate Detection

Uniqueness key: `(source, tender_id)`.

```
for each normalized tender:
    if (source, tender_id) not in DB:
        INSERT              → status = "New"
    else:
        compare content_hash
        if changed:  UPDATE → status = "Updated", refresh last_updated
        else:        IGNORE → refresh last_seen only
```

Stored per record: `content_hash`, `last_seen`, `last_updated`, `status`.
`content_hash` is computed over the normalized JSON excluding `last_updated` and `status`.

## Database Schema (POC)

Single table `tender`:

| Column          | Notes                                  |
|-----------------|----------------------------------------|
| id              | PK, autoincrement                      |
| source          | "GeM" or "CPPP"                        |
| tender_id       | Portal's tender identifier             |
| title           |                                        |
| department      |                                        |
| organisation    |                                        |
| estimated_value |                                        |
| published_date  |                                        |
| closing_date    |                                        |
| last_updated    |                                        |
| last_seen       | Refreshed on every crawl that sees it  |
| status          | New / Updated / Existing               |
| content_hash    | Dedup hash                             |
| tender_url      |                                        |
| document_url    |                                        |

Unique constraint: `(source, tender_id)`.

## Error Handling

A crawler failure never stops the run:

```
GeM fails → log error → continue with CPPP → include failure in run report
```

Every run logs (structured): start time, end time, source, tenders discovered, new, updated, failed.

## Extensibility (Phase 2 — Design For, Don't Build)

- New portals = new connector implementing the same interface; nothing else changes.
- Qualification Agent plugs in after deduplication as a downstream consumer.
- Bedrock/LangGraph modules attach to stored tenders; discovery pipeline is untouched.
- Repository abstraction allows SQLite → PostgreSQL (RDS) swap.
- Scheduler abstraction allows cron → EventBridge swap.
