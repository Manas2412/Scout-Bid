# 03 — Coding Standards

## Language & Tooling

- Python 3.12
- PEP8 compliance
- **Black** — formatting (must pass)
- **Ruff** — linting (must pass)
- Type hints mandatory on every function signature
- Pydantic for validation; SQLAlchemy for ORM

## Design Principles

- Single Responsibility Principle — one reason to change per module/class
- Functions < 50 lines where practical
- No business logic inside API routes; routes call services only
- Dependency injection where applicable (connectors, repository, scheduler)
- Favor readability over cleverness
- No placeholder implementations unless explicitly requested
- No unnecessary frameworks or dependencies

## Configuration

- No hardcoded URLs anywhere
- All configuration via environment variables (`.env` for local dev, never committed)
- Sensible defaults where safe; fail fast on missing required config

## Naming Conventions

### Files
```
snake_case.py        # gem.py, deduplication.py, repository.py
```

### Classes
```
DiscoveryAgent
GemConnector
CpppConnector
TenderRepository
```

### Functions
```
crawl_source()
extract_metadata()
normalize_record()
save_tender()
```

### Variables
```
tender_id
published_date
closing_date
```

### Constants
```
UPPER_CASE           # DEFAULT_TIMEOUT_SECONDS, GEM_BASE_URL (from env)
```

## Logging

Use structured logging (e.g., structlog or stdlib logging with JSON formatter).

Every crawler execution must log:

- Start time / end time
- Source (website)
- Number of tenders discovered
- New records
- Updated records
- Failed records

## Error Handling

- Connector failures are caught, logged, and reported — never propagated to kill the scheduler run.
- Per-tender extraction failures increment the failed counter and continue.
- No bare `except:`; catch specific exceptions.

## Testing

Minimum required:

- Unit tests for services (dedup, normalizer)
- Connector tests against saved HTML fixtures (never live sites in CI)
- Duplicate detection tests (insert / update / ignore paths)
- JSON schema validation tests (every connector output validates against the Pydantic model)

## Definition of Done

A feature is complete only when all of the following hold:

1. Code is fully typed
2. Tests pass
3. Ruff passes
4. Black passes
5. Documentation updated
6. No code path can create duplicate tenders
