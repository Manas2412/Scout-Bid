# DECISIONS — Architecture Decision Record

Chronological log of significant technology/architecture decisions for Phase 1.
Newest last. Each entry: context → decision → consequences.

---

## D1 — Python 3.12 via a local venv

**Context:** The dev machine had only Python 3.14; the harness (CLAUDE.md §6)
mandates Python 3.12.
**Decision:** Install Python 3.12.10 and build against a project-local `.venv`.
**Consequences:** Matches the mandated runtime exactly; dependency pins target
3.12. `.venv/` is git-ignored.

## D2 — Fully local, no AWS services except (dormant) Bedrock

**Context:** The only available AWS service is Bedrock; S3/RDS/Lambda/ECS/
EventBridge/CloudWatch/Secrets Manager are not available.
**Decision:** Phase 1 runs entirely locally: SQLite file DB, in-process run
state, manual trigger. No cloud SDK calls. Bedrock is absent from Phase 1 code.
**Consequences:** Zero infra to provision. Cloud-agnostic seams (repository,
trigger, classification) keep later swaps localized. Recorded also in
PROJECT_SCOPE and ARCHITECTURE.

## D3 — No scheduler in Phase 1 (manual trigger only)

**Context:** CLAUDE.md §6 originally listed a daily 08:00 IST scheduler; the
local-only constraint (D2) removes cron/EventBridge availability.
**Decision:** Drop the scheduler. Discovery starts only via the UI button /
`POST /api/v1/refresh`. A `TriggerService` is the single entrypoint a future
scheduler would call unchanged.
**Consequences:** No APScheduler dependency. `02_ARCHITECTURE.md` /
`01_PROJECT_SCOPE.md` updated: "daily sync" → "manual trigger".

## D4 — `app/core/` added for config + logging

**Context:** CLAUDE.md §7's structure has no home for cross-cutting config and
structured logging required by §8/§10.
**Decision:** Add `app/core/` (`config.py`, `logging.py`).
**Consequences:** One directory beyond §7. Config via `pydantic-settings`;
structured JSON logging via stdlib.

## D5 — `app/parsers/` split from connectors

**Context:** Government portals change HTML frequently; mixing fetch and parse
makes breakage hard to localize.
**Decision:** Separate parsing into `app/parsers/` (`gem_parser`, `cppp_parser`).
Connectors fetch + dispatch mode; parsers turn documents into raw dicts;
the normalizer validates.
**Consequences:** A layout change touches only one parser file. One directory
beyond §7.

## D6 — Three connector execution modes (mock / replay / live)

**Context:** Live gov portals have anti-bot friction; CI must never hit them.
**Decision:** Every connector supports `mock` (inline canned records; default),
`replay` (saved fixtures through the real parser), and `live` (Playwright).
**Consequences:** App boots and demos with zero network in `mock`. Parser bugs
are reproducible from fixtures in `replay`. Tests run without a browser.

## D7 — ConnectorRegistry with self-registration

**Context:** The agent must not know concrete connectors, so new portals add
cleanly.
**Decision:** Connectors self-register via `@ConnectorRegistry.register(name)`;
the agent enumerates the registry.
**Consequences:** Adding a portal = new connector + parser, no agent change.

## D8 — Content hash excludes `last_updated`, `status`, `last_seen`

**Context:** Dedup must treat re-observations of an unchanged tender as equal.
**Decision:** `content_hash` = SHA-256 over the normalized JSON minus
`last_updated` and `status` (and `last_seen`, which is not part of the schema).
**Consequences:** Corrigenda that change real fields (e.g. closing_date) mark
"Updated"; a pure timestamp change does not.

## D9 — Same-day status retention for dashboard cards

**Context:** Manual refresh may run several times a day; an unchanged
re-observation must not zero out "New Today".
**Decision:** On an unchanged re-observation, keep a `New`/`Updated` status if
its `last_seen` date is today; otherwise demote to `Existing`. `last_seen` is
always refreshed. Counts use `status` + `last_seen` day.
**Consequences:** "New/Updated Today" stay accurate through the day and roll off
on the next day's run.

## D10 — All timestamps normalized to IST

**Context:** Portals mix date formats and timezones (e.g. GeM UTC `Z`, CPPP
`dd-MMM-yyyy hh:mm a`).
**Decision:** Parse ISO first (never day-swap), then explicit Indian formats,
then a lenient day-first fallback; convert every timestamp to IST (`+05:30`).
**Consequences:** Consistent ISO 8601 output. Regression test guards the
ISO-no-day-swap case that once turned `2026-08-05` into `2026-05-08`.

## D12 — Live crawling: real data sources found for both portals

**Context:** The initial connectors were built against guessed structures and
returned nothing live (GeM XHR not captured; CPPP parsed homepage menus).
**Decision:** Inspected the real portals and rebuilt both against actual markup:
- **CPPP** — the dojo-rendered full-list page isn't reliably scrapable, but the
  homepage "Latest Tenders" box exposes 10 real tenders as detail links. The
  connector follows each link and `cppp_parser` reads the detail page's
  label/value rows (Tender ID, Organisation Chain, Published/Closing dates, Value).
- **GeM** — `bidplus.gem.gov.in/all-bids` **server-renders bid cards** into the
  HTML (`div.card`), so no XHR interception is needed; `gem_parser` reads the
  cards (Bid No + detail link, Items→title, Ministry/Department, Start/End dates).
**Consequences:** `CONNECTOR_MODE=live` pulls **20 real tenders** (10 + 10) in
~20s end-to-end, deduped into SQLite. Replay fixtures are now **real saved
pages** (`cppp/detail/*.html`, `gem/pages/page_1.html`). Known limits: first
listing page only (no live pagination yet); markup changes require re-tuning the
parser (isolated to one file each).

## D13 — Live discovery runs in a subprocess (Windows Playwright fix)

**Context:** Triggering a live run via `POST /refresh` crashed with
`NotImplementedError` from asyncio's `_make_subprocess_transport`. Playwright's
**sync** API launches its browser via an asyncio subprocess, which on Windows
cannot be created from a non-main thread — and FastAPI runs background tasks in a
threadpool. It worked in standalone scripts (main thread) but not via the API.
**Decision:** Run the whole discovery pipeline **out-of-process**. `app/cli.py`
(`python -m app.cli discover --out <file>`) runs the agent on its own process's
main thread (Playwright works) and writes the `RunReport` as JSON;
`TriggerService` launches it via `subprocess.run`, reads the report, and updates
the in-memory `RunTracker`. The subprocess shares the same SQLite file and
`.env`. A `runner` callable is injectable so tests never spawn a process.
**Consequences:** `POST /refresh` live runs work on Windows (~22s for 20 real
tenders). `app/cli.py` calls `init_db()` so it is safe to run standalone. Adds a
clean CLI entrypoint reusable by a future scheduler.

## D11 — Ruff config for FastAPI DI

**Context:** Ruff's B008 flags FastAPI's `Depends`/`Query` in argument defaults.
**Decision:** Mark them `extend-immutable-calls` rather than restructure routes.
**Consequences:** Idiomatic FastAPI routes pass linting.

## D14 — Qualification as a downstream consumer (additive tables)

**Context:** Phase 2 must add classification/scoring/review without disturbing the
working discovery pipeline.
**Decision:** New `qualification` and `review` tables reference `tender.id`; the
`QualificationAgent` consumes stored tenders after dedup. The Phase 1 `tender`
table, connectors, normalizer, and dedup engine are unchanged.
**Consequences:** Qualification is independently re-runnable (re-score without
re-crawl). New tables are created by the existing `init_db()`; existing data is
untouched.

## D15 — Honest partial scoring (coverage %, deferred = NULL not 0)

**Context:** Without EY credentials, Qualification Match (25%) and Win Probability
(15%) cannot be computed; in Increment 1 (metadata only) Competition (10%) also
cannot (needs the document).
**Decision:** Score only computable parameters, store the rest as `NULL` (never
`0`), and report a **Provisional Score** renormalized over the computed weight
plus a per-record **coverage %** (30% value-unknown, 50% value-known).
**Consequences:** No fabricated numbers. Deferred parameters activate unchanged
when EY data / documents arrive — the scoring interface is stable.

## D16 — Value parsed to a numeric band; unknown value never drops a tender

**Context:** Portals publish value inconsistently (crore/lakh/grouped/none); GeM
listings frequently omit it.
**Decision:** `value_parser` converts to whole rupees + a band; the eligibility
gate applies the ₹1 Cr minimum **only when value is known**. Unknown value passes
the gate and is suggested as *Monitor*.
**Consequences:** Real opportunities with an unpublished listing value are never
silently dropped; a human checks them.

## D17 — Deterministic-first spine (LLM deferred to Increment 2)

**Context:** Prove the gate → score → feedback loop before spending on inference.
**Decision:** Increment 1 uses rule-based tagging and a formula score, no LLM /
no document fetch. LLM settings exist but are dormant (`llm_enabled=false`).
**Consequences:** Fully deterministic, unit-testable, zero inference cost; LLM
tag-disambiguation, summaries, and document ingestion layer on in Increment 2
without changing the agent or API interfaces.

## D18 — Structured human feedback as the labelled dataset

**Context:** Free-text remarks are not trainable labels (problem statement §8/§9).
**Decision:** A review captures a controlled `decision` (Pursue/Drop/Monitor) +
controlled `reason_codes` + free `remarks`, plus a `qualification_snapshot` so a
later re-score never rewrites the historical label. `GET /export/reviews`
produces the CSV/JSON dataset.
**Consequences:** Clean labels accrue from day one; no model is trained in
Increment 1, but the training set is being built correctly.

## D19 — Tender-document ingestion as a cached enrichment stage

> Numbering note: `08_PHASE2_PLAN.md` §18 reserved **"D16"** for this decision,
> but D16 was already taken by Increment 1's value-band decision (the D14–D18
> block consumed the plan's reserved numbers). Filed here as **D19** to avoid
> rewriting an existing record; content is the plan's reserved decision.

**Context:** Increment 1 scored on metadata only, so Competition, EMD, and
location were unavailable and GeM's truncated listing titles under-tagged real
IT opportunities.
**Decision:** Add an additive `tender_document` table and a `document_ingest`
service that fetches each tender's PDF **once**, extracts text (pypdf), and
caches it with an `extraction_status` of `ok` / `no_document` / `failed`.
Ingestion is the first `QualificationAgent` stage (before classify/score), behind
`document_ingest_enabled`, isolating per-tender failures exactly like the
discovery agent isolates per-connector failures. Fetching sits behind an
injectable `DocumentFetcher` (default httpx for direct PDF links; a
Playwright-based fetcher can be injected for portals needing a rendered session),
so the pipeline stays offline-testable against a saved fixture PDF. Extracted
text feeds the classifier (fixing truncated-title under-tagging) and a rule-based
`document_fields` parser populates `emd` and `location`.
**Consequences:** Discovery, connectors, normalizer, and dedup are untouched.
Qualification stays independently re-runnable and idempotent (an `ok` extraction
is never refetched; `no_document`/`failed` retry on a later run). EMD/location
are now populated where the document exposes them; Competition scoring and the
LLM tag/summary passes remain deferred (Increment 2, part B). `pypdf` + `httpx`
added to requirements.

## D20 — Per-portal document resolution (tender_url is the source)

**Context:** Phase 1 discovery never populates `tender.document_url`, so
Increment 2a recorded `no_document` for every tender — the enrichment stage did
nothing on real data.
**Decision:** When `document_url` is empty, resolve the document from the
portal's `tender_url`: GeM's `…/showbidDocument/<id>` **is** the bid PDF, and
CPPP's `tender_url` is an HTML detail page whose visible text is extracted and
whose linked tender PDF (if any) is followed and extracted too. Dispatch is by
**content sniffing** (`%PDF` magic vs HTML) rather than a hard-coded per-source
branch, so it is correct for both portals and robust if either serves the other
type. `extraction_status` is `ok` when any text is recovered (`char_count > 0`),
`failed` on a fetch/parse error (including a fetched-but-empty document), and
`no_document` **only** when neither a `document_url` nor a `tender_url` exists.
The resolved URL is persisted onto the `tender_document` row.
**Consequences:** Real GeM/CPPP tenders now enrich (fixing the empty-metadata
under-tagging in practice, not just in principle). Per-tender and per-linked-doc
failures stay isolated; idempotency is unchanged (an `ok` extraction is never
refetched). Fetching stays behind the injectable `DocumentFetcher`, so the two
new paths are tested offline against a fixture PDF and a fixture HTML page.
Discovery, connectors, normalizer, and dedup remain untouched.

## D21 — Title-authoritative classification (fix Increment 2a precision regression)

**Context:** Classifying the full fetched page/PDF text produced false-positive
tags ("Construction of Highway NH-44" → Consulting; "Premises required…" →
App/Platform from portal chrome), and via the strong-in-scope override those
civil/hardware tenders wrongly passed the gate.
**Decision:** The **listing metadata (title + department + organisation) is
authoritative.** (1) Excluded categories are matched on the metadata only — the
document body can neither add nor remove an exclusion. (2) Tags are tracked by
source: `title_tags` (metadata) and `document_tags` (fetched body); the union is
shown for display/scoring, but **only a title tag may trigger the strong-in-scope
override** in the eligibility gate — a document-only tag can never flip an
excluded tender. (3) The body is not classified raw: HTML chrome (nav/header/
footer/aside + chrome-ish id/class) is stripped structurally at extraction, and
residual help/legal/portal boilerplate lines are removed before matching, so
menus like a "Software Development" link never masquerade as tender content.
Real-estate "premises required/for" titles are added to the excluded set.
**Consequences:** Civil/hardware/premises tenders stay gated even when the body
mentions in-scope words; genuine title tags still pass and the legitimate
strong-override (a strong IT title tag surviving a weak hardware exclusion) still
works. Document tags still broaden coverage for genuinely in-scope tenders
(GeM truncated-title fix, D19) without weakening the gate. `emd`/`location` still
parse from the full text; classification uses the cleaned text.

## D22 — Only title tags clear the gate; body tags are weak signals

**Context:** D21 split title vs document tags but still let the *union* satisfy
the domain gate, so every GeM tender (tagged Consulting/Data from bid-PDF
boilerplate) and CPPP civil/chemical tenders (tagged App/Platform from portal
detail text) passed — a flood of false positives.
**Decision:** Tags are stored by provenance — ``title_tags`` (authoritative) and
``body_tags`` (weak, secondary) plus the union ``tags`` for display/filter. The
eligibility **domain gate clears only when there is ≥1 title tag**
(``has_title_tag``); no title tag → ``out_of_scope_domain`` regardless of body
tags. **Strategic Fit is computed from title tags only**, so body tags can never
raise the score. Body tags still surface for display and coverage. Title stays
authoritative for exclusions (D21), and the civil/hardware exclusion set is
broadened — ``civil works`` / ``rehabilitation`` / ``retrofitting`` and a new
``goods_commodities`` category (ammonia, horse shoe, angle grinder, spares,
chemicals, rack server, …). Bare ``supply of`` is deliberately NOT an exclusion
(it would drop "supply of managed/software services"); the title-tag gate already
drops goods tenders that have no in-scope title tag.
**Consequences:** GeM boilerplate and CPPP civil/chemical tenders are gated;
genuine title opportunities ("Selection of PMU consultant for AI/ML platform")
still pass. Document enrichment keeps its value — body tags, EMD, and location
still populate for review — without letting boilerplate flip the gate. Additive
``title_tags`` / ``body_tags`` columns + schema fields (existing ``qualification``
rows must be re-computed; see the migration note below).

## D23 — GeM full-title capture + UTF-8 (Phase 1 parser fix)

**Context:** GeM clips the visible "Items" text ("Cyber Security Audit -
Securit…", "Retiblue Trypan blue 0 point 1…") and some names arrive mojibaked
("Chili (??? ?????)"). Truncated/garbled titles starve the title-authoritative
classifier (D22) and hide genuinely in-scope GeM tenders.
**Decision:** In `gem_parser.py`, capture the **full** item title by gathering
candidates from the item element's `title` / `aria-label` / `data-*` attributes
*and* its text node, then choosing the longest non-truncated, non-mojibaked
candidate (truncation = trailing ellipsis; mojibake = replacement char or "??? "
runs). Build the soup UTF-8-safely (`from_encoding="utf-8"` for `bytes` input) so
Unicode item names survive. Only when the listing HTML has no usable title, an
optional `document_resolver` supplies the tender's already-ingested bid-document
text, from which `extract_gem_item_field` pulls **just** the item/BOQ-title field
(never the whole PDF or boilerplate). The connector interface and Standard Tender
Schema are unchanged (the new parser param is optional and defaulted).
**Consequences:** In-scope GeM tenders (Cyber Security, AI/ML, …) tag correctly
from full titles; Unicode names are clean; the rare truly-missing title has a
high-confidence document fallback. Discovery stays additive — the resolver is
opt-in, so the live pipeline is unchanged unless a caller with the ingested
document supplies one.

## D24 — LLM enrichment via Bedrock (provider-abstracted, cached, isolated)

> Numbering note: `08_PHASE2_PLAN.md` §18 reserved **"D17"** for this decision,
> but D17 was already taken by Increment 1's deterministic-first record. Filed as
> **D24** to avoid rewriting history; content is the plan's reserved decision.

**Context:** Increment 2a gave honest partial scores; the LLM (§7) now activates
to lift coverage and rescue in-scope tenders that rule-based tagging misses.
**Decision:** A one-method provider seam — `app/llm/base.py` (`LLMClient.complete`),
`app/llm/bedrock.py` (Bedrock Runtime; boto3 imported lazily so tests/CI never
need it), `app/llm/prompts.py` (versioned templates, `PROMPT_VERSION`). An
`LLMEnricher` adds three things per tender: (a) **tag disambiguation** only when
the rule tagger found no *title* tag — LLM tags become title-authoritative
(D22), so they can clear the gate; (b) **entry-barrier extraction** from the
document → a computable **Competition** sub-score (coverage rises to 60% when the
value is known); (c) a short **summary**. Outputs are cached on the qualification
row (`llm_cache`) keyed by `PROMPT_VERSION` + a content hash — a re-run does not
re-call the LLM unless the prompt version or content changed. Every call runs at
low temperature; `model_version` records `llm:<PROMPT_VERSION>`. On any LLM error
or with `llm_enabled=false`, enrichment falls back to rule tags + a template
summary and never hard-fails (mirrors connector-failure isolation).
**Consequences:** Genuine tenders with unusual titles are recovered; Competition
becomes real; summaries aid review. Cost is bounded (cache + kill switch).
**Qualification Match and Win Probability stay NULL — never fabricated — until EY
data exists.** `boto3` added to requirements; additive `llm_cache` column
(existing `qualification` rows re-compute on the next run).

## D25 — Gate-aware LLM enrichment (cost/latency control)

**Context:** Increment 2b called the LLM once per crawled tender — a live qualify
fired ~64 Bedrock calls, most on goods/civil tenders already gated out, wasting
cost, latency, and (on misconfig) log volume.
**Decision:** The enricher exposes isolated primitives (`disambiguate_tags`,
`extract_competition`, `summarize`, `template_summary`) and the agent orchestrates
them around its own gate: (1) tag disambiguation runs **only** for a non-excluded,
untagged tender (a definitely-gated goods/civil tender is never sent to the LLM);
(2) entry-barrier extraction + summary run **only** once the tender clears the
gate. Gated tenders get the deterministic template summary and no LLM cost. This
turns a qualify run into roughly one LLM interaction per surviving opportunity
instead of one per tender. Caching, model_version stamping, and graceful fallback
(D24) are unchanged; deferred parameters remain NULL.
**Consequences:** A full qualify is cheap and fast even with a large batch; the
rescue path is preserved for genuinely ambiguous (non-excluded) tenders. Tradeoff:
gated tenders no longer receive an LLM summary — acceptable, since they are not
reviewed. (Per-run fail-fast on auth/validation errors was considered and
deferred.)

## D26 — Competition from tender-specific eligibility criteria (not boilerplate)

**Context:** The first Competition prompt asked yes/no "entry-barrier" signals,
which the LLM answered from generic per-portal boilerplate — so every GeM tender
scored 100 and every CPPP 40, uniformly and with no discriminating value.
**Decision:** The prompt now extracts THIS tender's **specific stated criteria** —
the actual minimum turnover figure, required years of experience, number of
similar past projects, and named certifications — explicitly ignoring generic
portal terms / GTC. Competition is scored from the **stringency** of those
figures (higher turnover / experience / project count / specialized certs ⇒
higher score, favouring a large firm). If the model finds **no tender-specific
criteria** (boilerplate only, ``has_specific_criteria=false`` / all null), or the
document could not be extracted (``extraction_status != ok`` ⇒ empty text),
Competition is **null (insufficient-data)** — never a default score. The rationale
cites the extracted specifics (e.g. "eligibility: turnover ≥ ₹50 Cr; 5 yrs
experience; 3 similar projects; CMMI Level 5") so a reviewer can verify; a generic
rationale would mean the score should have been null. `PROMPT_VERSION` bumped to
`bedrock-v2` (invalidates cached scores; `model_version` now `…/llm:bedrock-v2`).
**Consequences:** Competition is now a discriminating, verifiable signal instead
of a per-source constant; tenders whose documents state no concrete criteria
honestly report insufficient-data rather than inflating coverage.

---

## D27 — Prompt version is the cache key; bump on any prompt-or-scoring change

**Context:** Increment 2b served **stale** LLM results. The Competition prompt was
changed from the old generic entry-barrier form to the specific-criteria form
(D26) but `PROMPT_VERSION` was left at `bedrock-v2` across that change. Because the
LLM cache signature and `model_version` are keyed on `PROMPT_VERSION`, every row
already cached under `bedrock-v2` matched on signature and was reused — re-Qualify
kept returning the old `competition=100` with the generic rationale ("high turnover
threshold, heavy experience requirement, citations demanded, specialized
certifications"), and the new prompt never ran.
**Decision:** `PROMPT_VERSION` bumped `bedrock-v2 → bedrock-v3`, which changes every
cache signature and invalidates all previously cached enrichments (verified: all
120 stored rows become signature misses and recompute; `model_version` now reads
`…/llm:bedrock-v3`). The version comment now states the invariant explicitly — the
version covers the prompt **and its downstream scoring**, and must be bumped on any
material change to either. A regression test seeds a stale `bedrock-v1`
`competition=100` cache entry for identical content and asserts it is rejected and
recomputed to the specific-criteria score, so an unbumped prompt change can no
longer pass silently.
**Consequences:** Prompt/scoring changes are guaranteed to take effect on the next
run. Confirmed offline over the stored tender documents: Competition now **varies**
across tenders (e.g. 72 for 50 Cr/5 yr/3 similar/CMMI vs 40 for 10 Cr/3 yr/ISO) and
returns **null** on boilerplate-only and un-extractable documents. The one-time cost
is a full recompute on the next qualify run; no schema or data migration is needed.

---

## D28 — Content-hash + model_version idempotency, and the portfolio rollup

**Context:** Increment 3 (polish). A re-``qualify`` re-processed every stored
tender every run — re-ingesting documents and re-writing qualification rows even
when nothing had changed. Ingestion was idempotent only in the coarse sense (an
``ok`` extraction was never refetched), so a tender that genuinely *changed*
upstream (a new document under the same row) could keep serving stale text. The
executive-facing rollup the UI needed (pipeline value, breakdowns) had no home.
**Decision:** Idempotency is keyed on the pair *(tender ``content_hash``,
``model_version``)*, stored as ``source_content_hash`` on both ``tender_document``
and ``qualification``. Ingestion reuses a cached ``ok`` extraction **only while
the tender's ``content_hash`` matches** — a changed tender transparently refetches.
The agent skips a tender entirely (counted as ``skipped``) when it already has a
qualification from the **current** ``model_version`` and the **same** content hash,
and — when document enrichment is on — a successful cached document; a bumped model
version (e.g. the D27 ``PROMPT_VERSION`` bump) or changed content both fall through
to a full recompute. The two additive columns are back-filled onto a pre-existing
SQLite database by an idempotent ``ALTER TABLE … ADD COLUMN`` pass in ``init_db()``
(Phase 1 ships no migration tool by design; the pass only ever *adds* columns). A
new ``GET /portfolio`` aggregates the gate-passing pipeline — total qualified,
counts by tag / value band / latest-review decision, the ₹ ``Pursue`` pipeline
value, and a count of opportunities closing within a window — computed in Python
over the eligible set (POC scale, consistent with ``list_opportunities``). Missing
values never fabricate a number: an absent ``value_numeric`` adds 0 to pipeline
value, and an unparseable/absent closing date is simply not counted as upcoming.
The reviews export was hardened (deterministic ``\n`` terminator, no stray
``None`` tokens, UTF-8 JSON). The UI gains a small **Executive Summary** rendered
with pure-CSS bars — no chart library, per ``06_UI_GUIDELINES``.
**Consequences:** A re-run over an unchanged corpus is a cheap no-op (reported via
``skipped``), while correctness is preserved because any real change — to the
tender or to the model version — still forces a recompute. The portfolio endpoint
and Executive view give a reviewer the pipeline at a glance without heavy
visualization. All additive: discovery, the qualification interfaces, and the
Phase-1 ``tender`` table are unchanged.

---

## D29 — Estimated value recovered from the tender document (Financial un-defers)

**Context:** Qualified opportunities are IT-services RFPs, and those listings
almost never publish an estimated value — so ``value_band`` was ``unknown`` for
essentially every opportunity, the Financial sub-score stayed ``insufficient_data``,
coverage sat at ~50%, and the Executive **Pipeline Value** was ₹0 even for
Pursue-marked opportunities. But the tender *document* (PDF/HTML) almost always
states an estimated / contract / budget value.
**Decision:** The value is resolved in a strict precedence — **listing → document
(rule) → document (LLM) → unknown** — and the source is persisted on
``qualification.value_source`` so a document-derived figure is never mistaken for a
published one. A new rule parser (``parse_document_value``, alongside the EMD /
location parsers) is **label-anchored**: it matches an estimated-value / tender-value
/ contract-value / budget label followed by a currency amount (₹ / Rs / INR, or a
crore / lakh magnitude), and reuses the shared ``value_parser`` for the rupee
conversion. Bare integers are deliberately not matched, so a nearby EMD figure,
quantity, or date is never picked up as the contract value. On a rule miss, and only
for an **in-scope** tender (has a title tag, not excluded — the same cost-control
posture as D25), an LLM value-assist prompt runs; it is instructed to return the
headline value only (never the EMD / fee / penalty / unit rate) and ``null`` when
the document states none. If every source misses, the value stays ``unknown`` —
**never fabricated**. When a value is found, ``value_to_band`` yields a real band, so
Financial computes (coverage rises toward 60–80%) and the ``GET /portfolio`` Pursue
pipeline value — which sums ``value_numeric`` — reflects document-derived figures
automatically. The LLM value is cached in ``llm_cache`` and the prompt set bumped to
``PROMPT_VERSION = bedrock-v4`` (invalidates prior caches per D27). ``value_source``
is an additive column, back-filled by the D28 ``init_db()`` pass.
**Consequences:** IT-services opportunities that previously scored on Strategic Fit
alone now get a Financial sub-score and contribute to a meaningful pipeline value,
while the "never fabricate" contract is preserved — an opportunity with no stated
value anywhere still honestly reports ``unknown`` / "Needs value". All additive:
discovery, the qualification interfaces, and the Phase-1 ``tender`` table are
unchanged.

**Follow-up (bedrock-v5):** Real GeM bid PDFs state the value under the standard
field **"/ Estimated Bid Value"** with the amount linearized onto the *next line*
(e.g. ``Estimated Bid Value ⏎ 124235.1``), and often list a bidder **turnover
requirement** and a boilerplate ``"bid value more than Rs 10 Crore"`` clause that a
naive matcher would grab instead. The rule parser gained a strong-label pass that
(a) reads these GeM/standard value fields with a bare, cross-newline number, tried
**before** the currency-anchored matcher so the real field wins over boilerplate,
and (b) ignores a bare number < ₹1,000 beside a label (a stray count/percent, e.g.
"contract value up to 25 percent"). This recovers the value **deterministically**
for the dominant GeM case (no LLM call needed) and fixed a mis-fire that had read a
₹100 Cr boilerplate threshold as the value. Note the honest downstream effect: many
GeM IT-services tenders carry small Estimated Bid Values (< ₹1 Cr), so once the
value is known they are correctly gated by the ₹1 Cr minimum — extracting the value
can *reduce* the qualified set rather than inflate the pipeline. The version bump
forces a re-qualify over rows cached under v4 (D28 skip).

---

## D30 — Deepen CPPP/eprocure document ingestion (error pages + servlet attachments)

**Context:** Every CPPP tender's cached document was exactly 388 characters — the
text *"Stale Session / Your session has timed out."*. The connector stores an
ephemeral eprocure ``$DirectLink`` **session** URL; by the time ingestion fetches
it (a separate, later request) the session has expired and eprocure returns an
interstitial. Ingestion recorded that as a successful ``ok`` extraction, so the
error text masqueraded as the tender document (polluting classification/summary,
never yielding a value, and — because ``ok`` rows are cache-final — never retried).
Separately, when a *real* eprocure detail page is fetched, its RFP is served
through a download **servlet** whose href does not end in ``.pdf``, so the old
``.pdf``-suffix link matcher never followed it.
**Decision (ingestion-layer only; the connector is untouched):**
(1) **Error-page detection** — extracted HTML matching an expired-session /
access-denied / unavailable marker, with no attached document recovered, returns
empty text so the row is recorded ``failed`` (retryable) instead of ``ok``. A
previously-cached ``ok`` row that is actually an error page is no longer trusted by
the idempotency short-circuit — it is re-fetched, so the existing 388-char rows
self-heal on the next run (to a real document live, or an honest ``failed``).
(2) **Broadened linked-document discovery** — a candidate document link is
recognised from its href shape (``writereaddata`` / ``download`` / ``docId=`` /
``/resources/`` / a ``$DirectLink`` document component / ``.pdf``) **or** its anchor
text ("Download Tender Document", "NIT", "RFP", …), then **content-sniffed**
(``looks_like_pdf``) after fetch — the sniff, not the URL, is authoritative, so
over-matching only costs a fetch and never admits non-PDF bytes. Followed links are
still capped (``_MAX_PDF_LINKS``) and each failure is isolated.
**Consequences:** When run live, a fresh eprocure detail page now has its attached
RFP PDF fetched and extracted (feeding EMD/location/value and the classifier);
expired links no longer pollute the pipeline with error text and are honestly
retried. Offline/expired, the row is a clean ``failed`` rather than a false ``ok``.
The durable fix for the ephemeral ``$DirectLink`` (capturing a stable detail URL at
crawl time) remains a Phase-1 connector concern, deliberately out of scope here.

---

## D31 — Stable per-tender CPPP detail URL captured at crawl time

**Context:** The CPPP connector persisted, as ``tender_url``, the homepage's
ephemeral ``$DirectLink…sp=<token>`` **session** link used to reach a tender's
detail page. The ``sp`` token is an encrypted, session-scoped value that expires
within minutes, so by the time document ingestion fetched it the portal returned a
"Stale Session" page (the root cause behind D30). Worse, because ``content_hash``
covers ``tender_url`` (only ``last_updated``/``status`` are excluded), the token —
which differs on every crawl — changed the hash on **every** refresh, so every CPPP
tender was perpetually re-classified as *updated* and its document re-ingested each
run. The tender's own **Tender ID** (e.g. ``2026_ABC_123456_1``) on the detail page
is stable and identifying.
**Decision:** At crawl time the parser now builds ``tender_url`` from the stable
**Tender ID** via a configurable template
(``cppp_tender_detail_url_template``, default the eprocure
``page=FrontEndTenderDetails…tenderId={id}`` form; ``{tender_id}`` is URL-encoded),
instead of persisting the session link. The ephemeral crawl URL is kept only as a
fallback when a page yields no Tender ID (the stable URL is preferred but never
fabricated from an empty id). ``stable_detail_url`` is shared by the live parser and
the mock records. The template is externalised to settings so the exact eprocure
permalink scheme can be corrected without a code change. The live crawl still
*navigates* via the session link inside the Playwright session (that is how eprocure
serves the page); only the **persisted** handle changes.
**Consequences:** (1) A re-observed, unchanged CPPP tender now yields an identical
``content_hash`` — no more phantom "updated" churn or needless re-ingestion every
run. (2) The persisted URL is a durable, shareable, reconstructible handle rather
than an expired token; paired with D30, a link that does not resolve degrades to a
clean retryable ``failed`` instead of caching error text. Existing rows adopt the
stable URL on their next crawl. Note: eprocure still requires an active session to
render a specific tender via GET, so the durable URL is an identifier of record; the
complementary robustness (capturing the RFP text within the live session so no
re-fetch is needed) remains a future connector enhancement. Additive: the Standard
Tender Schema, discovery orchestration, and GeM path are unchanged.
