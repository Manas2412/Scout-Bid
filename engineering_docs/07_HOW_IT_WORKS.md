# 07 — How It Works (Current State)

A practical walkthrough of the running system: the end-to-end flow, what every
file does, the request lifecycle, and how to run it. Phase 1 = **discovery only**
(no LLM, no scoring, no cloud). Runs fully locally.

---

## 1. What it does, in one paragraph

You click **Refresh** (or call `POST /api/v1/refresh`). The backend launches a
discovery run that crawls two government procurement portals — **GeM**
(`bidplus.gem.gov.in`) and **CPPP** (`eprocure.gov.in`) — extracts each tender's
metadata, normalizes it into one common schema, deduplicates against what's
already stored, and saves new/changed tenders to a local SQLite database. The
React dashboard then lists them with search, filters, sorting, and a link to each
real tender page.

---

## 2. End-to-end flow

```
UI "Refresh"  ──►  POST /api/v1/refresh
                        │  (TriggerService.start: acquire single-run lock, 202)
                        ▼
                FastAPI background task ──► TriggerService.run_pipeline
                        │
                        ▼  launches a SEPARATE PROCESS (Playwright needs a main thread)
                python -m app.cli discover --out report.json
                        │
                        ▼
                DiscoveryAgent.run()               (orchestrator; no parsing, no AI)
                        │
                        ▼
                ConnectorRegistry.create_all()     → [GemConnector, CpppConnector]
                        │
        ┌───────────────┴───────────────┐
        ▼                               ▼
   GemConnector                    CpppConnector           each: crawl → extract → normalize
   crawl():  Playwright loads      crawl(): homepage →
     /all-bids (server-rendered      follow each tender's
     bid cards)                      detail link
   extract(): gem_parser reads     extract(): cppp_parser
     div.card blocks                 reads detail-page rows
   normalize(): NormalizerService (shared) → StandardTender + validation
        └───────────────┬───────────────┘
                        ▼
                DeduplicationService     (insert / update / ignore by content hash)
                        ▼
                TenderRepository → SQLite (bid_discovery.db)
                        ▼
                RunReport (JSON)  ──►  read back by TriggerService  ──►  RunTracker
                        ▼
UI polls GET /runs/latest until "completed", then reloads /stats + /tenders
```

Key properties:
- **One connector per source**, sharing the interface `crawl() / extract() /
  normalize()`. Neither knows the other exists.
- **A connector failure never stops the run** — it's caught, logged, recorded in
  the run report, and the next source proceeds.
- **No duplicates, ever** — uniqueness is `(source, tender_id)`, enforced both in
  the dedup logic and by a database constraint.

---

## 2b. Qualification flow (Phase 2)

Discovery answers *"what tenders exist?"*. Qualification answers *"which are worth
EY's attention, why, and what did the bid team decide?"*. It runs **downstream of
dedup** and never touches discovery. You click **Qualify** (or call
`POST /api/v1/qualify`).

```
UI "Qualify"  ──►  POST /api/v1/qualify
                        │  (QualificationTrigger.start: single-run lock, 202)
                        ▼
                QualificationAgent.run()          (orchestrator; per-tender isolation)
                        │
                        ▼  for each stored tender:
        ┌───────────────────────────────────────────────────────────┐
        │  Idempotency fast-path (D28):                              │
        │   already qualified under the CURRENT model_version AND    │
        │   the SAME content_hash (and an ``ok`` cached document)?   │
        │   → skip (counted as ``skipped``); no rework.              │
        └───────────────────────────────┬───────────────────────────┘
                        ▼ (else recompute)
   1. Document ingest   → fetch the tender PDF/HTML once, extract text, cache in
      (D16/D19/D20)        ``tender_document``; refetched only if content_hash changed
                        ▼
   2. Classify          → rule tags from the TITLE (authoritative) + body tags
      (taxonomy)           (weak/display); boilerplate stripped first (D21/D22)
                        ▼
   3. LLM enrich        → gate-aware (D25): tag disambiguation only when untagged;
      (Bedrock, cached)    for gate-passers, Competition from the tender's SPECIFIC
                           stated criteria (D26) + a summary. Cached on ``llm_cache``
                           by ``PROMPT_VERSION`` + content hash (D24/D27)
                        ▼
   4. Eligibility gate  → in-scope title tag? value ≥ ₹1 Cr (when known)? not an
      (hard filter)        excluded category? → pass / gated + suggested decision
                        ▼
   5. Score             → explainable weighted **provisional score** + per-record
      (weights)            **coverage %**; deferred params stay NULL, never 0
                        ▼
                ``qualification`` row (upsert, stamped model_version + content hash)
                        ▼
UI polls GET /qualify/latest until "completed", then reloads /portfolio + /opportunities
```

The human then reviews an opportunity and records a decision (**Pursue / Drop /
Monitor**) with controlled reason codes via `POST /opportunities/{id}/review`; the
row plus a snapshot of the qualification at decision time is the **labelled
dataset** (`GET /export/reviews`, CSV or JSON). `GET /portfolio` rolls the
gate-passing pipeline up for the Executive view.

Key properties:
- **Additive and downstream** — discovery, the connectors, and the `tender` table
  are untouched; qualification reads stored tenders and writes its own tables.
- **A per-tender failure never stops the run** — mirrors the discovery agent's
  per-connector isolation.
- **Idempotent** — an unchanged corpus under an unchanged model is a cheap no-op;
  a changed tender or a bumped `model_version` forces a clean recompute (D28).
- **Honest partial scoring** — parameters that need EY data (Qualification Match,
  Win Probability) are reported NULL, and Competition is NULL on boilerplate — the
  UI shows "Needs EY data" rather than a fabricated number.

---

## 3. File-by-file reference

### Backend — `app/`

#### Entry points & wiring
| File | What it does |
|------|--------------|
| `app/main.py` | FastAPI app factory. On startup: creates the SQLite tables, registers connectors, and attaches the shared `RunTracker` + `TriggerService` to `app.state`. Adds CORS for the Vite dev server. Exposes `/health`. This is what `uvicorn app.main:app` serves. |
| `app/cli.py` | Command-line entrypoint: `python -m app.cli discover --out <file>`. Runs one discovery pipeline **in its own process** and writes the `RunReport` as JSON. Used by the trigger service so Playwright runs on a process main thread (Windows requirement). Safe to run standalone. |

#### Core (cross-cutting) — `app/core/`
| File | What it does |
|------|--------------|
| `core/config.py` | All settings via `pydantic-settings`, loaded from `.env`. Holds portal URLs, timeouts, `CONNECTOR_MODE` (mock/replay/live), DB URL, CORS origins. **No URLs are hardcoded elsewhere.** `get_settings()` returns a cached instance. |
| `core/logging.py` | Structured **JSON logging** setup (stdlib only). Every log line is one JSON object with timestamp/level/logger/message plus any structured context (source, counts, run_id…). |

#### Schema (the data contract) — `app/schemas/`
| File | What it does |
|------|--------------|
| `schemas/tender.py` | The **Standard Tender Schema** (`StandardTender`, 12 fields, strict). Every connector must return exactly this. Also the API response models (`TenderRead`, `TenderListResponse`, `StatsResponse`, `RefreshResponse`, `RunReport`, `SourceRunStat`) and the `Source` / `TenderStatus` enums. `content_payload()` defines what the dedup hash covers. |

#### Database — `app/database/`
| File | What it does |
|------|--------------|
| `database/models.py` | SQLAlchemy `Tender` table. Columns = the schema fields + dedup bookkeeping (`content_hash`, `last_seen`, `status`). **Unique constraint on `(source, tender_id)`** and indexes for the stat queries. |
| `database/session.py` | Engine + session factory built from `DATABASE_URL`. `init_db()` creates tables (no Alembic in Phase 1). `session_scope()` = transactional context (commit/rollback). `get_session()` = request-scoped session for the API. |
| `database/repository.py` | `TenderRepository` — the **only** place that queries the DB. Lookups, insert, list with search/filter/sort/pagination, stat counts. Also `tender_to_read_model()` (ORM→API) and `apply_standard_fields()` (schema→ORM). Swapping to PostgreSQL later touches only this + the DB URL. |

#### Services (the business logic) — `app/services/`
| File | What it does |
|------|--------------|
| `services/normalizer.py` | `NormalizerService` — turns a connector's raw dict into a validated `StandardTender`: whitespace cleanup, **date parsing to ISO 8601 in IST** (ISO-safe so `YYYY-MM-DD` is never day-swapped), fills optionals with `""`, forces `status=""`. Rejects records missing essential fields (`NormalizationError`). Shared by all connectors. |
| `services/deduplication.py` | `DeduplicationService` — **the most important logic**. Computes a SHA-256 `content_hash` (excluding `last_updated`/`status`), then: not seen → INSERT (`New`); hash changed → UPDATE (`Updated`); unchanged → IGNORE (refresh `last_seen`; keeps `New`/`Updated` the same day, else demotes to `Existing`). |
| `services/run_tracker.py` | `RunTracker` — thread-safe, in-memory. Enforces the single-run lock (backs the `409`) and holds the latest `RunReport` for `/runs/latest` and `/stats`. |
| `services/trigger.py` | `TriggerService` — the single entrypoint to start a run. `start()` reserves the lock + records a "running" report; `run_pipeline()` launches `app.cli` as a **subprocess**, reads its report, updates the tracker, releases the lock. A future scheduler would call this same service. |
| `services/playwright_fetch.py` | Small generic Playwright "render a URL to HTML" helper (live mode). Currently the connectors use their own tuned fetch logic; kept as a shared utility. |

#### Agent (orchestrator) — `app/agents/`
| File | What it does |
|------|--------------|
| `agents/discovery.py` | `DiscoveryAgent` — orchestration only. Iterates the registry's connectors, runs each `discover()`, isolates failures, feeds tenders to the dedup engine within one DB transaction, and builds the `RunReport`. **No parsing, no AI.** |

#### Connectors (one per portal) — `app/connectors/`
| File | What it does |
|------|--------------|
| `connectors/base.py` | `BaseConnector` (abstract) — defines `crawl() / extract() / normalize()` and the template `discover()` that chains them and counts discovered/failed. Dispatches by mode: `mock` (canned records), `replay` (saved fixtures), `live` (Playwright). |
| `connectors/registry.py` | `ConnectorRegistry` — connectors self-register via `@ConnectorRegistry.register("GeM")`. The agent enumerates the registry, so adding a portal changes nothing in the agent. `load_builtin_connectors()` imports the connector modules to trigger registration. |
| `connectors/gem.py` | `GemConnector`. Live: Playwright loads `/all-bids` (GeM server-renders the bid cards) and returns the HTML. Mock: inline sample bids. Delegates parsing to `gem_parser`. |
| `connectors/cppp.py` | `CpppConnector`. Live: Playwright loads the homepage, collects the "Latest Tenders" detail links, and fetches each detail page. Mock: inline sample tenders. Delegates parsing to `cppp_parser`. |

#### Parsers (HTML/markup → raw dict) — `app/parsers/`
| File | What it does |
|------|--------------|
| `parsers/gem_parser.py` | Parses GeM `div.card` bid cards (Bid No + detail link, Items→title, Ministry/Department, Start/End dates) into raw dicts. |
| `parsers/cppp_parser.py` | Parses a CPPP tender **detail page**'s label/value rows (Tender ID, Organisation Chain, Published/Closing dates, Value) into raw dicts. |

*Parsers are isolated so that if a portal changes its markup, only one small file changes — connectors, agent, and API are untouched.*

#### API (thin routes) — `app/api/`
| File | What it does |
|------|--------------|
| `api/routes.py` | The `/api/v1` endpoints (see §4). Routes only parse params, call the repository/services, and shape responses — **no business logic**. |
| `api/deps.py` | FastAPI dependencies: request-scoped DB session + repository, and access to the app-scoped `RunTracker` / `TriggerService`. Overridden in tests. |

### Frontend — `app/ui/`
| File | What it does |
|------|--------------|
| `ui/index.html`, `ui/src/main.jsx` | Vite entry and React mount. |
| `ui/vite.config.js` | Dev server config; **proxies `/api` and `/health` to the backend** (`:8000`), so no backend host is hardcoded and there's no CORS friction in dev. |
| `ui/tailwind.config.js`, `ui/postcss.config.js`, `ui/src/index.css` | TailwindCSS setup and base styles. |
| `ui/src/api.js` | Thin fetch client for the five endpoints. |
| `ui/src/App.jsx` | The dashboard: state for filters/sort/page, data loading, and the **Refresh flow** (POST → poll `/runs/latest` until `completed` → reload stats + table; shows "A sync is already running" on `409`). |
| `ui/src/useDebounce.js` | Debounces the search box so typing doesn't fire a request per keystroke. |
| `ui/src/components/StatsCards.jsx` | The three summary cards (Total / New Today / Updated Today) + last-sync line. |
| `ui/src/components/Filters.jsx` | Search box + Source and Status dropdowns. |
| `ui/src/components/TenderTable.jsx` | The table: sortable Published/Closing columns, status badges, "View" → opens the real tender URL. |
| `ui/src/components/StatusBadge.jsx` | New (green) / Updated (yellow) / Existing (gray) pill. |
| `ui/src/components/Pagination.jsx` | Prev/Next pagination (25 per page). |

### Tests — `tests/`
| File | What it verifies |
|------|------------------|
| `tests/conftest.py` | Shared fixture: an isolated in-memory SQLite session (never the real DB, never live sites). |
| `tests/test_repository.py` | Repository lookups, writes, search/filter/sort, pagination, stat counts. |
| `tests/test_normalizer.py` | Date parsing (incl. ISO-no-day-swap, IST conversion), cleanup, essential-field rejection. |
| `tests/test_deduplication.py` | Insert/update/ignore paths, hash stability, same-day status retention, key uniqueness. |
| `tests/test_registry_and_base.py` | The `discover()` pipeline + registry registration. |
| `tests/test_discovery_agent.py` | Orchestration, connector-failure isolation, run report counts. |
| `tests/test_trigger.py` | Single-run lock (409), report handling, lock released on error. |
| `tests/test_cppp_connector.py`, `tests/test_gem_connector.py` | Parsers + connectors against **real saved fixtures**; every output validates against the schema. |
| `tests/test_api.py` | All five endpoints (in-memory DB + fakes): list/search/filter, 404, stats, 202/409 refresh, runs/latest. |
| `tests/fixtures/**` | Real saved portal pages for replay/parse tests (`cppp/detail/*.html`, `gem/pages/page_1.html`). |

---

## 4. API endpoints (`/api/v1`)

| Method & path | Purpose |
|---------------|---------|
| `GET /tenders` | List tenders. Params: `q` (search title/dept), `source`, `status`, `sort` (e.g. `-published_date`), `page`, `page_size` (≤100). Returns items + total. |
| `GET /tenders/{id}` | One tender by DB id; `404` if missing. |
| `GET /stats` | Cards: `total_tenders`, `new_today`, `updated_today`, `last_run_at`. |
| `POST /refresh` | Start a discovery run. `202` with a `run_id`; `409` if one is already running. |
| `GET /runs/latest` | The most recent run report (per-source discovered/new/updated/failed); `404` before the first run. |
| `POST /qualify` | Start a qualification run over stored tenders. `202` with a `run_id`; `409` if one is already running. |
| `GET /qualify/latest` | The most recent qualification run report (per-source processed/passed/gated/skipped); `404` before the first run. |
| `GET /opportunities` | List qualified opportunities. Params: `source`, `tag`, `value_band`, `decision`, `min_score`, `include_gated`, `sort`, `page`, `page_size`. |
| `GET /opportunities/{id}` | One opportunity (tender + qualification + latest review); `404` if not qualified. |
| `POST /opportunities/{id}/review` | Record a human decision (Pursue/Drop/Monitor) + controlled reason codes → the labelled dataset. |
| `GET /portfolio` | Executive rollup of the qualified pipeline: total qualified, counts by tag / value band / decision, ₹ Pursue pipeline value, opportunities closing within `upcoming_days` (default 30). |
| `GET /export/reviews` | Download the labelled review dataset. `fmt=csv` (default) or `fmt=json`. |

---

## 5. Connector modes (`CONNECTOR_MODE` in `.env`)

| Mode | Behaviour | Use |
|------|-----------|-----|
| `mock` | Returns inline canned records — no network, no browser. | Instant demo / offline fallback / CI. |
| `replay` | Parses saved pages under `tests/fixtures/` with the real parser. | Debugging a parser without hitting the site. |
| `live` | Playwright crawls the real portals. | Real discovery (~20s for 20 tenders). |

---

## 6. How to run

**Backend**
```bash
python -m venv .venv
.venv/Scripts/activate            # Windows
pip install -r requirements.txt
python -m playwright install chromium   # for live mode
cp .env.example .env              # then set CONNECTOR_MODE=live for real data
uvicorn app.main:app --reload     # http://127.0.0.1:8000  (docs at /docs)
```

**Frontend**
```bash
cd app/ui
npm install
npm run dev                       # http://localhost:5173
```

Open the dashboard, click **Refresh**, wait ~20s in live mode, and the real
tenders appear.

**Quality gates**
```bash
python -m pytest        # 77 tests
python -m black .
python -m ruff check .
```

---

## 7. Data model (the `tender` table)

| Column | Meaning |
|--------|---------|
| `id` | Primary key. |
| `source` | `"GeM"` or `"CPPP"`. |
| `tender_id` | Portal's tender identifier. **Unique with `source`.** |
| `title`, `department`, `organisation`, `estimated_value` | Metadata (strings). |
| `published_date`, `closing_date`, `last_updated` | ISO 8601 (IST). |
| `status` | `New` / `Updated` / `Existing` (set by the dedup engine). |
| `tender_url`, `document_url` | Links. |
| `content_hash` | SHA-256 over the normalized JSON (excl. `last_updated`/`status`) — drives change detection. |
| `last_seen` | Refreshed every run that observes the tender. |

---

## 8. Known limitations (Phase 1, intentional)

- Live mode fetches the first listing page per source (~10 each). Multi-page
  pagination is deferred to Phase 2.
- Live parsing depends on current portal markup; a layout change needs a quick
  re-tune of the affected parser (one file).
- No scheduler (manual trigger only), no auth, no LLM — all by design. Bedrock
  plugs into a future `ClassificationAgent` downstream of dedup. See
  `PROJECT_SCOPE.md`, `ARCHITECTURE.md`, and `DECISIONS.md`.
