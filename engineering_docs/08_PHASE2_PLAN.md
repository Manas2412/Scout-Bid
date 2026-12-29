# 08 — Phase 2 Plan: Qualification & Human-in-the-Loop (Prototype)

> **Prototype scope (locked).** Sources: **GeM + CPPP only**. **No EY credentials
> data** yet — so scoring is limited to what the tender itself reveals. **LLM is
> enabled from v1** (credentials available). Data comes from **listing cards +
> the tender document (PDF)** for both portals. This plan is *additive*: it hangs
> new modules **downstream of the existing deduplication engine**. Connectors,
> the discovery agent, the normalizer, the dedup engine, and the Standard Tender
> Schema contract are **untouched**. See `02_ARCHITECTURE.md` (Extensibility) and
> `ROADMAP.md` (Phase 2 preview).

---

## 1. Purpose

Phase 1 answers *"what tenders exist?"*. Phase 2 answers *"which of them are
worth EY's attention, why, and what did the bid team decide?"* — turning the raw
discovery list into a **qualified, ranked, summarized opportunity pipeline** with
**structured human feedback** captured as a labelled dataset for future learning.

This document is the spec the codebase is built against. It follows the same
Definition of Done as Phase 1 (`03_CODING_STANDARDS.md`): fully typed, Black +
Ruff clean, tested, docs updated.

---

## 2. What changes vs. Phase 1

Everything new runs **after** a tender is deduplicated and stored. Discovery is
unchanged.

```
[ PHASE 1 — unchanged ]
Refresh → DiscoveryAgent → Connectors (GeM|CPPP) → Normalizer → Dedup → tender table
                                                                            │
                                                                            ▼
[ PHASE 2 — new, additive ]
                                         QualificationAgent  (orchestrator; downstream consumer)
                                                    │
        ┌──────────────┬──────────────┬────────────┴───────┬──────────────┐
        ▼              ▼              ▼                     ▼              ▼
   Document        Classifier    Eligibility            Scoring       Summarizer
   Enrichment      (tags)        Gate (hard filter)     Engine        (LLM)
   (fetch PDF →    rule + LLM    in-scope? value≥₹1Cr?  weighted,     per opp.
    extract text)                                        explainable
        └──────────────┴──────────────┴────────────────────┴──────────────┘
                                                    │
                                                    ▼
                                    qualification table  (agent output)
                                                    │
                                                    ▼
                        API → UI  (Tags · Score · Summary · Decision · Remarks)
                                                    │
                                                    ▼
                        review table  (human decision + reason codes + remarks)
                                                    │
                                                    ▼
                        Labelled dataset export  → seeds the future learning loop
```

**Key architectural rule (unchanged from Phase 1):** the qualification layer is a
*consumer* of stored tenders. It never reaches back into connectors or parsers.
A future Bid Intelligence / Recommendation agent plugs in the same way.

---

## 3. Honest scoring model (the most important design decision)

The problem-statement scoring model has five weighted parameters. **Two of them
cannot be computed without EY's own data**, so this prototype does **not fake
them** — it computes what the tender reveals and marks the rest as deferred.

| Parameter | Weight | Prototype | Source of signal |
|-----------|--------|-----------|------------------|
| Strategic Fit | 30% | ✅ Full | Domain tags from title + document |
| Financial Attractiveness | 20% | ✅ Where value known | Parsed value → bands (>₹1/₹5/₹10 Cr) |
| Competitive Advantage (entry barriers) | 10% | ⚠️ Partial | Eligibility requirements extracted from the tender doc |
| Qualification Match | 25% | ⛔ Deferred | **Needs EY turnover/certs/manpower profile** |
| Win Probability | 15% | ⛔ Deferred | **Needs EY client history / references** |

**Coverage = 60% of the model's weight.** To stay honest we report **two
numbers**:

- **Provisional Score (0–100):** the available weighted sub-scores, re-normalized
  over the 60% that is computable. Used for ranking.
- **Coverage:** `60%` — displayed alongside every score so no one mistakes a
  provisional score for a full qualification.

The deferred parameters are stored as `null` (not `0`), shown greyed in the UI as
*"Needs EY data"*. When EY data arrives later, they light up with **no change to
the scoring interface** — the seam is designed in now.

---

## 4. New pipeline stages (in execution order)

Each stage is a single-responsibility service; the `QualificationAgent` chains
them, isolating per-tender failures exactly like the discovery agent isolates
per-connector failures.

1. **Document Enrichment** — fetch the tender's document (PDF) for the tender,
   extract text, store it. Skips tenders already enriched (idempotent).
2. **Classification** — assign domain tags (rule-based first pass, LLM second
   pass for ambiguous cases).
3. **Eligibility Gate** — deterministic hard filter: in-scope domain AND not an
   excluded category AND value ≥ ₹1 Cr *where known*. Unknown value ⇒ **Monitor**,
   never auto-drop.
4. **Scoring** — the weighted, explainable model from §3.
5. **Summarization** — a short LLM summary per opportunity that survives the gate.
6. **Human Review (async)** — reviewer records Decision + reason codes + remarks.

Stages 1–5 are automated (run under the trigger). Stage 6 is user-driven via the
UI and persisted separately.

---

## 5. Data model changes

Phase 1's `tender` table is **not modified**. New tables reference it by
`tender.id`, keeping discovery pure and making qualification independently
re-runnable (re-score without re-crawling).

### 5.1 `tender_document`
Raw extracted content, cached so we fetch each PDF once.

| Column | Notes |
|--------|-------|
| id | PK |
| tender_id | FK → tender.id (unique) |
| document_url | Source of the PDF |
| extracted_text | Full text (TEXT) |
| extraction_status | `ok` / `no_document` / `failed` |
| char_count | Sanity metric |
| fetched_at | ISO 8601 IST |

### 5.2 `qualification`
Agent output, one row per tender (re-computable).

| Column | Notes |
|--------|-------|
| id | PK |
| tender_id | FK → tender.id (unique) |
| opportunity_id | Stable public id (`{source}:{tender_id}`) |
| tags | JSON array of domain tags |
| value_numeric | Parsed ₹ (int, paise-free) or `null` |
| value_band | `<1Cr` / `1-5Cr` / `5-10Cr` / `10Cr+` / `unknown` |
| emd | Extracted EMD string |
| location | Extracted location |
| eligibility_pass | bool |
| gate_reason | Why gated (e.g. `out_of_scope_domain`, `below_min_value`) |
| strategic_fit_score | 0–100 |
| financial_score | 0–100 or `null` |
| competition_score | 0–100 or `null` |
| qualification_match_score | **always `null` in prototype** (deferred) |
| win_probability_score | **always `null` in prototype** (deferred) |
| provisional_score | 0–100 (ranking) |
| coverage_pct | int (60 in prototype) |
| score_breakdown | JSON — per-parameter raw score + weight + contribution + rationale |
| summary | LLM summary text |
| model_version | Tag/score/prompt version for reproducibility |
| qualified_at | ISO 8601 IST |

### 5.3 `review` (the labelled dataset)
Human-in-the-loop output. **This is the training data.** Kept separate from
`qualification` so the label set is clean and exportable.

| Column | Notes |
|--------|-------|
| id | PK |
| tender_id | FK → tender.id |
| decision | `Pursue` / `Drop` / `Monitor` |
| reason_codes | JSON array from the controlled vocabulary (§11) |
| remarks | Free-text nuance |
| reviewer | String (no auth in prototype; free-text initials) |
| reviewed_at | ISO 8601 IST |
| qualification_snapshot | JSON copy of the score at review time (so a later re-score doesn't rewrite history) |

---

## 6. Module layout

New files only; nothing in existing folders is renamed. Matches `CLAUDE.md` §7
conventions (snake_case files, one responsibility each).

```
app/
├── agents/
│   └── qualification.py        # QualificationAgent — orchestrator (no parsing, no scoring math inline)
├── services/
│   ├── document_ingest.py      # fetch tender PDF + extract text
│   ├── classifier.py           # tag assignment (rule + LLM)
│   ├── eligibility.py          # hard gate rules
│   ├── scoring.py              # weighted explainable score
│   └── summarizer.py           # LLM summary
├── llm/
│   ├── base.py                 # LLMClient interface (provider-agnostic)
│   ├── bedrock.py              # Bedrock implementation
│   └── prompts.py              # versioned prompt templates
├── qualification/
│   ├── taxonomy.py             # tags, excluded categories, reason-code vocab, value bands
│   └── weights.py              # scoring weights + coverage config
├── database/
│   └── models.py               # + TenderDocument, Qualification, Review (extend, not replace)
├── schemas/
│   └── qualification.py        # Pydantic: QualificationRead, ReviewCreate, ReviewRead, etc.
└── api/
    └── routes.py               # + qualification/review/export endpoints
```

---

## 7. LLM integration

- **Provider abstraction.** `app/llm/base.py` defines `LLMClient.complete(prompt,
  *, max_tokens, temperature) -> str`. `bedrock.py` implements it via the AWS
  Bedrock Runtime (`aws_region` / `bedrock_model_id` already exist as dormant
  settings in `core/config.py` — Phase 2 activates them). Swapping providers later
  touches one file.
- **Determinism & reproducibility.** Every LLM call runs at low temperature and
  records a `model_version` on the output. Prompts are versioned in `prompts.py`
  so a re-run is auditable.
- **Cost & idempotency.** Enriched text and LLM outputs are **cached in the DB**;
  re-running qualification does not re-call the LLM unless `model_version` changed
  or the tender content changed (content hash reused from Phase 1's dedup idea).
- **Graceful degradation.** If the LLM is unavailable, classification falls back
  to the rule-based tagger and summary falls back to a template — the pipeline
  never hard-fails on an LLM error (mirrors Phase 1's connector-failure isolation).
- **Uses:** (a) tag disambiguation, (b) entry-barrier extraction from the tender
  document, (c) opportunity summary. Value/EMD/location extraction is rule-first,
  LLM-assist on miss.

---

## 8. Classification (tags)

Controlled tag vocabulary (from the problem statement's In-Scope list), defined in
`taxonomy.py`:

`PMU`, `AI/ML`, `GenAI`, `Data`, `Cloud`, `Cybersecurity`, `Consulting`,
`Enterprise Architecture`, `Digital Transformation`, `App/Platform Development`,
`Smart Governance`.

Method: keyword/pattern rules give a first, cheap, testable pass over
title + document text; the LLM resolves ambiguous or untagged records. A tender
may carry multiple tags. Zero relevant tags ⇒ candidate for the out-of-scope gate.

---

## 9. Eligibility gate (deterministic hard filter)

A tender **passes** only if all hold:

1. **In scope:** has ≥1 domain tag AND does **not** match an excluded category —
   civil works / construction, hardware-only procurement, facility management,
   pure manpower outsourcing (`taxonomy.EXCLUDED_CATEGORIES`).
2. **Minimum value:** `value_numeric ≥ ₹1 Cr` **when known**. If value is
   `unknown`, the tender is **not dropped** — it is marked `Monitor` so a human
   can check the document. (GeM listings frequently omit value.)

Failing tenders get `eligibility_pass = false` + a `gate_reason` and are **kept in
the DB** (not deleted) so the filter is auditable and reversible.

---

## 10. Scoring engine

All sub-scores are 0–100 and stored with their rationale in `score_breakdown`.

- **Strategic Fit (30%)** — from tags: priority tags (PMU, AI/ML, GenAI, Digital
  Transformation, Consulting) score highest; adjacent tags lower; keyword density
  in the document as a tie-breaker.
- **Financial Attractiveness (20%)** — value band mapping per the problem
  statement: `1–5 Cr` = base, `5–10 Cr` = higher, `10 Cr+` = highest;
  `unknown` ⇒ `null` (excluded from the provisional total, flagged in UI).
- **Competitive Advantage (10%)** — from entry barriers extracted from the tender
  document (high turnover threshold, heavy experience/citation requirements,
  specialized certifications ⇒ higher score, since barriers favor a large firm).
- **Qualification Match (25%)** and **Win Probability (15%)** — `null` (deferred,
  §3).

**Provisional Score** = weighted sum of available sub-scores, renormalized over
their combined available weight (0.60 in the prototype), scaled to 0–100.
`coverage_pct` is stored and displayed with every score.

Weights live in `weights.py` so re-weighting is a config change, not a code
change — and so the deferred parameters activate cleanly when EY data lands.

---

## 11. Human-in-the-loop feedback (the labelled dataset)

Feedback is **structured**, not a free-text box — this is what makes it trainable
later.

- **Decision** (required, single choice): `Pursue` / `Drop` / `Monitor`.
- **Reason codes** (required, multi-select from a controlled vocabulary in
  `taxonomy.py`):
  - *Pursue:* `strategic_client`, `large_value`, `strong_references`,
    `existing_relationship`, `favorable_eligibility`.
  - *Drop:* `low_value`, `unfavorable_eligibility`, `non_core_domain`,
    `jv_requirement`, `excessive_competition`, `geographic_limitation`.
  - *Monitor:* `value_unconfirmed`, `awaiting_corrigendum`, `borderline_relevance`.
- **Remarks** (optional free text) — nuance for humans; not a training label.
- A **snapshot** of the qualification at review time is stored on the review row,
  so re-scoring never corrupts the historical label.

Export endpoint produces a clean `CSV/JSON` of `(features → decision + reason
codes)` — the dataset a future model trains on. **No model is trained in this
prototype;** we only accrue clean labels (per problem statement §9).

---

## 12. API additions (base `/api/v1`)

Existing endpoints unchanged. New:

| Method & path | Purpose |
|---------------|---------|
| `POST /qualify` | Run the qualification pipeline over stored tenders (`202`; single-run lock, mirrors `/refresh`). Optionally chained after `/refresh`. |
| `GET /opportunities` | Qualified list: tender + qualification joined; filter by `tag`, `value_band`, `min_score`, `decision`, `eligibility`; sort by `provisional_score`. |
| `GET /opportunities/{id}` | Full opportunity: metadata + document highlights + score breakdown + summary + latest review. |
| `POST /opportunities/{id}/review` | Submit a human decision (decision + reason codes + remarks). |
| `GET /export/reviews` | Download the labelled dataset (CSV/JSON). |

Routes stay thin (`CLAUDE.md` §3): parse → service → shape response.

---

## 13. UI additions

Extends the existing dashboard; keeps it minimal (`06_UI_GUIDELINES.md` ethos).

- **New table columns:** `Tags`, `Score` (with `coverage%` chip), `Decision`.
- **Score breakdown:** click the score → panel showing each parameter's
  sub-score, weight, contribution, and rationale; deferred params greyed as
  *"Needs EY data"*.
- **Opportunity detail panel:** summary, key extracted fields (value, EMD,
  location, eligibility highlights), and the external links (unchanged from the
  Phase 1 view behavior — *left as-is per current decision*).
- **Review control:** Decision dropdown + reason-code multi-select + remarks,
  posting to the review endpoint; the row reflects the saved decision.
- **New filters:** by tag, value band, decision, and a min-score slider.
- **"Qualify" action:** button to run qualification (or auto-run after Refresh).

Deferred to a later increment: the full Executive Dashboard (pipeline value,
win-rate, portfolio landscape) from the problem statement — needs review volume
first.

---

## 14. Config additions (`core/config.py`)

New environment-driven settings (no hardcoding, per `03_CODING_STANDARDS.md`):

- `llm_provider` (default `bedrock`), activate existing `aws_region` /
  `bedrock_model_id`.
- `llm_max_tokens`, `llm_temperature`, `llm_enabled` (kill-switch → rule/template
  fallback).
- `min_opportunity_value_inr` (default `10000000` = ₹1 Cr).
- `document_fetch_timeout_seconds`, `document_max_bytes`.
- `scoring_model_version`, `tagging_model_version`.

---

## 15. Testing requirements

Same bar as Phase 1 (fixtures, never live sites in CI):

- **Eligibility gate:** in-scope/out-of-scope, min-value pass/fail, unknown-value →
  Monitor.
- **Scoring:** deterministic sub-scores from fixture inputs; provisional-score
  renormalization; deferred params stay `null`; breakdown is complete.
- **Classifier:** rule-based tags from fixture text; LLM path mocked.
- **Value/EMD/location parsing:** currency and format variants → correct band.
- **Document ingest:** extraction from a saved fixture PDF; `no_document` and
  `failed` paths.
- **LLM services:** injected fake `LLMClient`; fallback-on-error path.
- **Review:** decision + reason-code validation; snapshot capture; export shape.
- **API:** all new endpoints incl. `202/409` on `/qualify`, review round-trip,
  export download.

Target: keep the suite green and extend the count meaningfully beyond Phase 1's
~80.

---

## 16. Build order (increments)

**Increment 1 — deterministic spine (no LLM path exercised yet):**
schema/tables → `taxonomy` + `weights` → rule-based classifier → eligibility gate
→ scoring (metadata only) → `QualificationAgent` + `/qualify` → `/opportunities`
API → UI columns + review capture + export. *Proves the gate→score→feedback loop
end to end.*

**Increment 2 — document + LLM enrichment:**
`document_ingest` (PDF fetch + extract) → LLM client (Bedrock) → LLM tag
disambiguation + entry-barrier extraction + summaries → wire into scoring
(financial/competition improve as real values/barriers appear). *Raises quality;
interfaces from Increment 1 don't change.*

**Increment 3 — polish:**
score-breakdown panel, filters/sorting, caching/idempotency hardening, export
formats, docs + `DECISIONS.md` entries.

---

## 17. Out of scope for this prototype

- EY credentials matching, Qualification Match & Win Probability scoring (deferred,
  §3) — data not available yet.
- Model training / prediction (win probability, pursue/drop prediction) — we only
  collect labels this round.
- Sources beyond GeM + CPPP (state portals, aggregators, agency sites, social).
- Authentication / multi-user, real scheduler, PostgreSQL, S3 document storage —
  same Phase-1 boundaries; seams remain designed-for.
- Changing the Phase-1 GeM/CPPP link/view behavior — **explicitly left as-is**.

---

## 18. New Decision Records to append to `DECISIONS.md`

- **D14** — Qualification as a downstream consumer (new tables, connectors
  untouched).
- **D15** — Honest partial scoring: 60% coverage, deferred params `null` not `0`.
- **D16** — Tender-document ingestion (fetch + extract) as a cached enrichment
  stage.
- **D17** — LLM behind a provider abstraction (Bedrock), cached + versioned, with
  rule/template fallback.
- **D18** — Structured HITL feedback (decision + reason codes) as the labelled
  dataset; free-text remarks are context, not labels.

---

*This plan is design-for-extensibility: when EY credentials and outcome data
arrive, the deferred scoring parameters and the learning loop attach through the
seams defined here — with no rework of discovery or the qualification interfaces.*
