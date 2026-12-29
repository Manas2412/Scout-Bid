# 06 — UI Guidelines

**Stack:** React + Vite + TailwindCSS. Keep the UI intentionally minimal. No authentication.

## Dashboard Layout

```
------------------------------------------------
Bid Discovery Dashboard                [Refresh]
------------------------------------------------
[ Total Tenders ]  [ New Today ]  [ Updated Today ]
------------------------------------------------
Search: [____________]   Source: [All ▾]  Status: [All ▾]
------------------------------------------------
Title | Department | Source | Published | Closing | Status | Actions
------------------------------------------------
```

## Components

### Summary Cards
Three cards from `GET /stats`: Total Tenders, New Today, Updated Today. Show `last_run_at` as small text ("Last sync: 08:00 IST").

### Search & Filters
- Free-text search (title, department) — debounced, hits `GET /tenders?q=`
- Source filter: All / GeM / CPPP
- Status filter: All / New / Updated / Existing

### Table
Columns: Title, Department, Source, Published, Closing, Status, Actions.

- Sortable by Published and Closing dates
- Paginated (25 per page)
- Actions: "View" → opens `tender_url` in a new tab

### Status Badges

| Status   | Badge |
|----------|-------|
| New      | 🟢 green |
| Updated  | 🟡 yellow |
| Existing | ⚪ gray |

### Refresh Button
Calls `POST /refresh`. While a run is in progress: disable the button, show a spinner. Poll `GET /runs/latest` until complete, then reload stats and table. If `409`, show "A sync is already running."

## User Capabilities

Search, filter, sort, refresh. Nothing else in Phase 1.

## Phase 2 — Qualification UI (Increment 1)

Extends the same dashboard; still minimal. Implements `08_PHASE2_PLAN.md` §13.

```
------------------------------------------------
Bid Discovery Dashboard          [Refresh][Qualify]
------------------------------------------------
[ Total Tenders ]  [ New Today ]  [ Updated Today ]
------------------------------------------------
Tag:[All▾] Value:[All▾] Decision:[All▾] Min score:[——●——]   Export reviews (CSV)
------------------------------------------------
Title | Department | Source | Tags | Score(cov%) | Decision | Actions
------------------------------------------------
```

- **Qualify button:** `POST /qualify`, poll `GET /qualify/latest` until
  `completed`, then reload. `409` → "A qualification run is already in progress."
  Refresh is unchanged (discovery only); the two are separate runs.
- **Main table → `GET /opportunities`** (gated-out tenders excluded by default,
  sorted `-provisional_score`). New columns: **Tags**, **Score** (provisional
  score + a small `coverage%` chip), **Decision**.
- **Score breakdown:** clicking the score opens a slide-over panel — summary,
  key fields (value, EMD, location, eligibility), external links (Phase 1 View
  behavior unchanged), and a per-parameter table (weight, sub-score,
  contribution, rationale). Deferred / insufficient params are greyed as
  **"Needs EY data"**.
- **Review control:** Decision (Pursue/Drop/Monitor) + reason-code multi-select
  (controlled vocabulary, grouped by decision) + remarks → `POST
  /opportunities/{id}/review`; the row then shows the saved decision (a
  human-saved decision replaces the dashed "suggested" pill).
- **Filters:** Tag, Value band, Decision, and a 0–100 min-score slider.
- **Export:** "Export reviews (CSV)" links to `GET /export/reviews?fmt=csv`.
- **Empty state:** when `/opportunities` returns 0, show *"No qualified
  opportunities in this batch"* (informational, **not** an error) — the gate
  correctly rejects out-of-scope tenders.

Controlled vocabularies live in `app/ui/src/constants.js`, mirrored from
`app/qualification/taxonomy.py` (single source of truth; the API validates).

## Non-Goals

No auth, no user settings, no charts, no tender detail editing, no dark-mode toggle work beyond Tailwind defaults. Keep it boring and fast. The full Executive Dashboard (pipeline value, win-rate, portfolio landscape) is deferred to a later increment.
