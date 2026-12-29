# Bid Discovery Agent — Phase 1 POC

Automatically discovers government tenders from **GeM** and **CPPP**, normalizes
them into one schema, deduplicates, stores them in SQLite, and shows them in a
minimal dashboard. **Phase 1 = discovery only** (no scoring, no LLM, no cloud).

Runs **entirely locally**. The only available AWS service is Bedrock and it is
**not used in Phase 1**. No scheduler — discovery is triggered manually.

## Architecture

```
Manual Trigger → TriggerService → DiscoveryAgent → ConnectorRegistry
   → Connector (GeM | CPPP)  →  Parser  →  Normalizer  →  Deduplication
   → SQLite (TenderRepository)  →  FastAPI  →  React Dashboard
```

Full design in `engineering_docs/` (`CLAUDE.md` is the engineering harness;
`DECISIONS.md` and `ROADMAP.md` track decisions and progress).

## Prerequisites

- Python 3.12
- Node.js 18+ (LTS)

## Backend

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows;  source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
python -m playwright install chromium   # only needed for CONNECTOR_MODE=live
cp .env.example .env

uvicorn app.main:app --reload     # http://127.0.0.1:8000
```

The SQLite database is created automatically on first startup. API docs at
`http://127.0.0.1:8000/docs`.

### Connector modes (`CONNECTOR_MODE` in `.env`)

| Mode | Behaviour |
|------|-----------|
| `mock` (default) | Inline canned sample records — no network, app works out of the box |
| `replay` | Parses saved fixtures under `tests/fixtures/` with the real parser |
| `live` | Fetches the real portals with Playwright |

## Frontend

```bash
cd app/ui
npm install
npm run dev                        # http://localhost:5173  (proxies /api → :8000)
```

Open the dashboard, click **Refresh** to run discovery, then search/filter/sort.

## Tests & quality gates

```bash
python -m pytest        # 80 tests: repository, normalizer, dedup, connectors, agent, API
python -m black .
python -m ruff check .
```

## API (base `/api/v1`)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/tenders` | list with `q`, `source`, `status`, `sort`, `page`, `page_size` |
| GET | `/tenders/{id}` | single tender |
| GET | `/stats` | total / new today / updated today / last run |
| POST | `/refresh` | start a discovery run (`202`, or `409` if one is running) |
| GET | `/runs/latest` | latest run report |
