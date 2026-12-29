# ROADMAP

## Phase 1 — Discovery POC (local) — ✅ COMPLETE

Build order and status (each module: fully typed, Black + Ruff clean, tested).

| # | Module | Status |
|---|--------|--------|
| 1 | Scaffolding — config (pydantic-settings), structured logging, Standard Tender schema, tooling | ✅ |
| 2 | Database — SQLAlchemy `tender` model, `(source, tender_id)` unique constraint, SQLite auto-create | ✅ |
| 3 | `TenderRepository` — lookups, writes, filter/sort/paginate, stat counts | ✅ |
| 4 | Normalizer — ISO date parsing (IST), whitespace cleanup, essential-field guard | ✅ |
| 5 | Deduplication — content hash, insert/update/ignore, same-day status retention | ✅ |
| 6 | `BaseConnector` + `ConnectorRegistry` — crawl/extract/normalize, mock/replay/live | ✅ |
| 7 | `DiscoveryAgent` — orchestration, per-connector failure isolation, run report | ✅ |
| 8 | `TriggerService` + `RunTracker` — manual trigger, single-run lock (409) | ✅ |
| 9 | CPPP connector + parser + fixtures | ✅ |
| 10 | GeM connector + parser + fixtures | ✅ |
| 11 | FastAPI — `/tenders`, `/tenders/{id}`, `/stats`, `/refresh`, `/runs/latest` | ✅ |
| 12 | React + Vite + Tailwind dashboard | ✅ |

**Verified end-to-end:** 77 backend tests pass; UI builds; **live run pulled 20
real tenders (10 GeM + 10 CPPP) from the actual portals in ~20s**, deduped into
SQLite and shown on the dashboard; dedup produces no duplicates on repeat runs.

### Live crawling — WORKING (see DECISIONS.md D12)
- **CPPP**: homepage "Latest Tenders" → follow detail links → parse detail pages.
- **GeM**: `/all-bids` server-renders bid cards → parse HTML cards directly.
  Full item title captured from `title`/`aria-label`/`data-*` (not the clipped
  text), UTF-8-safe, with a bid-document item-field fallback (D23).
- Parsers validated against real saved pages (replay fixtures).

### Known Phase 1 limitations (intentional)
- Live fetches the first listing page only (10 per source); multi-page
  pagination is deferred to Phase 2.
- Live parsing depends on current portal markup; a layout change requires
  re-tuning the affected parser (isolated to one file per source).

## Phase 2 — Increment 1 (qualification spine) ✅

Deterministic classify → eligibility gate → explainable score → persist →
structured human review → labelled-dataset export. **No LLM, no document
ingestion, metadata only.** Purely additive and downstream of the existing dedup
engine — the Phase 1 discovery pipeline (connectors, normalizer, dedup) is
untouched. See `08_PHASE2_PLAN.md` §16 and DECISIONS D14–D18.

| # | Delivered | Status |
|---|-----------|--------|
| 1 | Taxonomy + weights — domain tags, exclusions, reason codes, value bands, scoring weights | ✅ |
| 2 | `value_parser` — ₹ string → whole rupees + band (crore/lakh/grouped/none) | ✅ |
| 3 | `classifier` — rule-based domain tagging (deterministic, no LLM) | ✅ |
| 4 | `eligibility` — hard gate; ₹1 Cr minimum applied only when value is known | ✅ |
| 5 | `scoring` — explainable **provisional score** over computed weights + per-record **coverage %** (deferred params = NULL, never 0) | ✅ |
| 6 | `qualification_trigger` — in-process single-run lock | ✅ |
| 7 | `QualificationAgent` — orchestrates consume-stored-tenders → classify → gate → score → persist | ✅ |
| 8 | `qualification` + `review` tables (reference `tender.id`) + repository; created by existing `init_db()`, Phase 1 `tender` unchanged | ✅ |
| 9 | API — `POST /qualify`, `GET /qualify/latest`, `GET /opportunities`, `GET /opportunities/{id}`, `POST /opportunities/{id}/review`, `GET /export/reviews` | ✅ |
| 10 | Structured human feedback → labelled dataset (CSV/JSON export) | ✅ |
| 11 | ~40 new tests (value parser, classifier, eligibility, scoring, agent, API) | ✅ |

**Intentionally deferred to Increment 2:** LLM tag-disambiguation + summaries
(settings dormant, `llm_enabled=false`); tender-document (PDF) ingestion — so
Competition score and EMD/location stay `null` (insufficient-data); Qualification
Match and Win Probability stay `null` (need EY data). Per-record coverage is
therefore 30% (value unknown) or 50% (value known), reported honestly with every
score.

**Frontend (delivered, backend-first after API lock) ✅:** Qualify button
(poll `qualify/latest`); main table switched to `GET /opportunities` with
Tags / Score (+coverage% chip) / Decision columns; score-breakdown slide-over
(deferred params greyed "Needs EY data"); review control (decision +
controlled reason codes + remarks → `POST /opportunities/{id}/review`, row
reflects the saved decision); filters (tag / value band / decision / min-score
slider); "Export reviews (CSV)"; informational empty-state for all-gated
batches. Phase 1 GeM/CPPP View behavior unchanged. See `06_UI_GUIDELINES.md`.

## Phase 2 — Increment 2, part A (document ingestion) ✅

Additive tender-document enrichment, downstream of dedup; discovery untouched
(see `08_PHASE2_PLAN.md` §4–§5, DECISIONS D19).

| # | Delivered | Status |
|---|-----------|--------|
| 1 | `tender_document` table — cached extracted text + `extraction_status` (ok / no_document / failed), char_count, fetched_at | ✅ |
| 2 | `document_ingest` service — fetch each PDF once (injectable `DocumentFetcher`, default httpx), pypdf extraction, per-tender failure isolation, idempotent | ✅ |
| 3 | Ingestion wired as the first `QualificationAgent` stage, behind `document_ingest_enabled`; extracted text feeds the classifier (fixes GeM truncated-title under-tagging) | ✅ |
| 4 | `document_fields` — rule-based EMD + location parsing → populated on the qualification row | ✅ |
| 5 | Tests against a saved fixture PDF incl. no_document + failed paths | ✅ |
| 6 | Per-portal source resolution (D20): GeM `tender_url` PDF, CPPP HTML detail + linked PDF, content-sniffed; resolves the empty-`document_url` gap so real tenders actually enrich (+ GeM/CPPP fixtures & tests) | ✅ |
| 7 | Precision fix (D21): title-authoritative exclusions, title-only strong-override, HTML-chrome + boilerplate stripped before tagging, title vs document tags tracked — civil/hardware/premises tenders stay gated despite in-scope body text (+ precision tests) | ✅ |
| 8 | False-positive flood fix (D22): domain gate + Strategic Fit use **title tags only** (body tags are weak/display-only); `title_tags`/`body_tags` persisted; civil/goods exclusions broadened (rehabilitation, retrofitting, ammonia, spares, …) — GeM boilerplate & CPPP civil/chemical tenders gated (+ tests) | ✅ |

**Deferred to Increment 2, part B:** Competition scoring from the document, LLM
tag-disambiguation + summaries (`llm_enabled` still false), EY-data parameters.

## Phase 2 — Increment 2, part B (LLM enrichment) ✅

Bedrock LLM behind a provider seam, additive and isolated (see
`08_PHASE2_PLAN.md` §7–§10, DECISIONS D24).

| # | Delivered | Status |
|---|-----------|--------|
| 1 | `app/llm/` — `base.LLMClient`, `bedrock.BedrockLLMClient` (lazy boto3), `prompts` (versioned) | ✅ |
| 2 | `LLMEnricher` — tag disambiguation (only when no title tag; LLM tags title-authoritative), entry-barrier extraction → computable **Competition** (coverage → 60%), opportunity summary | ✅ |
| 3 | Cached on `llm_cache` (signature = `PROMPT_VERSION` + content hash); re-run does not re-call unless prompt/content changed; `model_version` stamps `llm:<ver>` | ✅ |
| 4 | Graceful fallback (rule tags + template summary) on LLM error / `llm_enabled=false` — never hard-fails | ✅ |
| 5 | Qualification Match + Win Probability still **NULL** (no EY data — not fabricated) | ✅ |
| 6 | Tests with injected fake `LLMClient` (Bedrock never called in CI) | ✅ |

| 7 | **Gate-aware** (D25): excluded tenders make zero LLM calls; barriers + summary run only for gate-passers → ~1 LLM interaction per surviving opportunity, not per tender | ✅ |
| 8 | **Competition from specific criteria** (D26): extracts the tender's stated turnover/experience/similar-projects/certifications, scores by stringency, cites them in the rationale; null on boilerplate or failed extraction (no per-source constant) | ✅ |

Enable in `.env` (`LLM_ENABLED=true`, `AWS_REGION`, `BEDROCK_LLM_MODEL`) once
credentials are set; leave off to run fully deterministic.

A stale-cache defect from this increment was fixed under **D27**: the LLM cache
signature/`model_version` are keyed on `PROMPT_VERSION`, which was not bumped when
the Competition prompt changed, so a re-run served the old scores. The version was
bumped (invalidating all cached rows) and a regression test now guards it.

## Phase 2 — Increment 3 (polish) ✅

Hardening and executive-facing polish. Purely **additive** — no qualification
interface changed; the deterministic spine and LLM path are untouched except for
the idempotency guard (`08_PHASE2_PLAN.md` §16).

| # | Deliverable | Status |
|---|-------------|--------|
| 1 | **Idempotency (D28):** `source_content_hash` stored on `tender_document` + `qualification`; ingestion refetches only when the tender's `content_hash` changed; the agent skips a tender whose `content_hash` **and** `model_version` are both unchanged (reported as `skipped`). A bumped model version or changed content forces a clean recompute | ✅ |
| 2 | Additive schema back-fill in `init_db()` (`ALTER TABLE … ADD COLUMN`, idempotent) so the new columns land on a pre-existing SQLite DB with no migration tool | ✅ |
| 3 | `GET /portfolio` — executive rollup over the qualified pipeline: total qualified, counts by tag / value band / decision, **Pursue pipeline value** (₹), and opportunities closing within a window | ✅ |
| 4 | Export formats hardened: reviews CSV (deterministic LF, no stray `None`, `restval`/`extrasaction` guards) and JSON (UTF-8) both clean | ✅ |
| 5 | **Executive Summary** UI — total qualified, pipeline value, closing-soon, and tag / value-band breakdowns as small pure-CSS bars (no chart library, per `06_UI_GUIDELINES`) | ✅ |
| 6 | Tests: ingest refetch-on-hash-change, agent skip / recompute-on-hash / recompute-on-version-bump, portfolio aggregation + upcoming-window, clean CSV/JSON export | ✅ |
| 7 | **Value from the document (D29):** estimated/contract/budget value recovered from the tender text — rule parser (label-anchored ₹/Cr/Lakh, incl. GeM's next-line "Estimated Bid Value") first, LLM value-assist on miss (in-scope only), resolved listing → document → LLM → unknown and stamped on `value_source`. Financial un-defers (coverage → 60–80%) and Executive Pipeline Value reflects document-derived Pursue values; unknown stays unknown, never fabricated (+ rule hit/miss + agent value/no-value tests) | ✅ |
| 8 | **Deepen CPPP ingestion (D30):** recognise eprocure expired-`$DirectLink` "Stale Session" interstitials as `failed` (retryable, and a cached error page is no longer trusted → self-heals); follow eprocure attachment **servlet** links (non-`.pdf`, matched by href/anchor-text then content-sniffed) so the linked RFP PDF is fetched and extracted live (+ stale-session, servlet-link, and error-page-with-PDF tests) | ✅ |
| 9 | **Stable CPPP tender_url (D31):** persist a durable Tender-ID-based detail URL (configurable `cppp_tender_detail_url_template`) captured at crawl time instead of the ephemeral `$DirectLink…sp=<token>` session link — ends the per-crawl `content_hash` churn (every CPPP tender was flagged "updated" each run) and gives ingestion a reconstructible handle; crawl URL kept only as a no-Tender-ID fallback (+ stable-URL and fallback tests) | ✅ |

## Phase 2 — Later increments (design-for, not built)

- **Classification/Qualification Agent** consuming stored tenders downstream of
  dedup (Bedrock plugs in here; connectors untouched).
- **Scheduler** (cron/EventBridge) calling the existing `TriggerService`.
- **PostgreSQL** via the existing `TenderRepository` abstraction.
- **Object storage (S3)** for downloaded tender documents.
- Live pagination + hardened live selectors; optional LLM summarization.
