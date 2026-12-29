# CLAUDE.md — Bid Discovery Agent

**Version:** 0.1 (Phase 1 POC)
**Status:** Active — single source of truth for all code generation in this repository.

This file contains only the rules Claude must always follow. Human-readable design documents live in `docs/`. If a rule here conflicts with anything else, this file wins.

---

## 1. What This Project Is

A Phase 1 POC that automatically discovers tenders from Indian government procurement portals (GeM, CPPP), normalizes them into one standard schema, deduplicates them, stores them in SQLite, and shows them in a minimal dashboard.

**Phase 1 = discovery only.** No qualification, no scoring, no AI reasoning.

## 2. Hard Boundaries (Never Implement in Phase 1)

- Bid qualification, scoring, or win probability
- Recommendation engine or human feedback loop
- RAG, vector databases, embeddings
- Bedrock / LLM calls (except optional summarization if explicitly requested)
- LangGraph or multi-agent orchestration
- Authentication or multi-user support
- PostgreSQL (SQLite only for POC; keep repository layer swappable)

Design so Phase 2 modules can be added without refactoring, but never build them.

## 3. Architecture Rules

```
Scheduler → Discovery Agent → Connector (GeM | CPPP) → Metadata Extractor
→ Normalizer → Standard JSON → Deduplication Engine → SQLite → Dashboard
```

- One connector per source. Connectors never know about each other.
- Every connector exposes the same interface: `crawl()`, `extract()`, `normalize()`.
- The Discovery Agent orchestrates; it performs no parsing and no AI reasoning.
- No business logic in API routes. Routes call services only.
- A connector failure never stops the run — log it, continue with the next source, include it in the run report.

## 4. Schema Contract (Non-Negotiable)

Every connector MUST return exactly this JSON. No custom fields, no missing keys.

```json
{
  "source": "",
  "tender_id": "",
  "title": "",
  "department": "",
  "organisation": "",
  "estimated_value": "",
  "published_date": "",
  "closing_date": "",
  "last_updated": "",
  "status": "",
  "tender_url": "",
  "document_url": ""
}
```

Validated with Pydantic. Full field definitions: `docs/05_JSON_SCHEMA.md`.

## 5. Duplicate Detection (Most Important Logic)

Uniqueness key: `(source, tender_id)`. Never insert the same tender twice.

```
if (source, tender_id) not in DB:
    INSERT  → status = "New"
else:
    compare content_hash
    if changed:  UPDATE → status = "Updated", refresh last_updated
    else:        IGNORE → refresh last_seen only
```

Every record stores `content_hash`, `last_seen`, `last_updated`, `status`.
The hash is computed over the normalized JSON (excluding `last_updated`, `status`).

## 6. Technology Stack (Do Not Substitute)

| Layer      | Choice                                   |
|------------|------------------------------------------|
| Backend    | Python 3.12, FastAPI                     |
| Crawling   | Playwright (primary), BeautifulSoup (fallback). No Selenium unless Playwright cannot support a site. |
| Database   | SQLite via SQLAlchemy                    |
| Validation | Pydantic                                 |
| Frontend   | React + Vite, TailwindCSS                |
| Scheduler  | Daily at 08:00 IST + manual trigger      |

## 7. Repository Structure

```
bid-discovery/
├── app/
│   ├── agents/
│   │   └── discovery.py
│   ├── connectors/
│   │   ├── gem.py
│   │   └── cppp.py
│   ├── services/
│   │   ├── scheduler.py
│   │   ├── deduplication.py
│   │   └── metadata.py
│   ├── database/
│   │   ├── models.py
│   │   └── repository.py
│   ├── api/
│   │   └── routes.py
│   ├── schemas/
│   └── ui/
├── tests/
├── docs/
└── CLAUDE.md
```

New files go where the structure says. Do not invent new top-level directories.

## 8. Coding Standards

- Python 3.12, PEP8, Black, Ruff — all must pass before a feature is done
- Type hints mandatory on every function signature
- Functions < 50 lines where practical; Single Responsibility Principle
- No hardcoded URLs — configuration via environment variables only
- Dependency injection where applicable
- Structured logging (see §10)

## 9. Naming Conventions

| Kind      | Convention   | Examples                                      |
|-----------|--------------|-----------------------------------------------|
| Files     | snake_case   | `gem.py`, `deduplication.py`                  |
| Classes   | PascalCase   | `DiscoveryAgent`, `GemConnector`, `TenderRepository` |
| Functions | snake_case   | `crawl_source()`, `extract_metadata()`, `normalize_record()`, `save_tender()` |
| Variables | snake_case   | `tender_id`, `published_date`, `closing_date` |
| Constants | UPPER_CASE   | `DEFAULT_TIMEOUT_SECONDS`                     |

## 10. Logging

Every crawler run logs, structured: start time, end time, source, tenders discovered, new records, updated records, failed records.

## 11. Testing Requirements

Minimum: unit tests, connector tests (against fixtures, not live sites), duplicate detection tests, JSON schema validation tests.

## 12. Definition of Done

A feature is complete only when: code is fully typed, tests pass, Ruff passes, Black passes, documentation is updated, and no path can create duplicate tenders.

## 13. How Claude Should Work Here

- Follow the folder structure and reuse existing abstractions.
- Never introduce unnecessary frameworks or dependencies.
- Keep Phase 1 simple; write production-quality code, not placeholders (unless explicitly requested).
- Favor readability over cleverness.
- When in doubt about scope, check §2 — if it's listed there, don't build it.
- Read the relevant file in `docs/` before implementing a module.

## 14. Document Map

| File                        | Purpose                          |
|-----------------------------|----------------------------------|
| `docs/01_PROJECT_SCOPE.md`  | Goals, scope, success criteria   |
| `docs/02_ARCHITECTURE.md`   | Components, workflow, extensibility |
| `docs/03_CODING_STANDARDS.md` | Detailed standards and conventions |
| `docs/04_API_CONTRACTS.md`  | FastAPI endpoint contracts       |
| `docs/05_JSON_SCHEMA.md`    | Tender schema field definitions  |
| `docs/06_UI_GUIDELINES.md`  | Dashboard layout and behavior    |
| `docs/07_HOW_IT_WORKS.md`   | Current-state walkthrough + file-by-file reference |
