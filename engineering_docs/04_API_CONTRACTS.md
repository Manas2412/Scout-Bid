# 04 — API Contracts

FastAPI backend. All routes are thin — they call services only. No authentication in Phase 1.

Base path: `/api/v1`

## Endpoints

### GET /tenders

List tenders with search, filter, sort, and pagination.

Query parameters:

| Param     | Type   | Notes                                    |
|-----------|--------|------------------------------------------|
| q         | str    | Free-text search across title/department |
| source    | str    | "GeM" or "CPPP"                          |
| status    | str    | "New", "Updated", "Existing"             |
| sort      | str    | e.g. "published_date", "-closing_date"   |
| page      | int    | Default 1                                |
| page_size | int    | Default 25, max 100                      |

Response `200`:

```json
{
  "items": [ { ...Standard Tender Schema..., "id": 1 } ],
  "total": 240,
  "page": 1,
  "page_size": 25
}
```

### GET /tenders/{id}

Single tender by database id. Response `200`: Standard Tender Schema + `id`. `404` if not found.

### GET /stats

Dashboard summary cards.

```json
{
  "total_tenders": 240,
  "new_today": 12,
  "updated_today": 3,
  "last_run_at": "2026-07-29T08:00:00+05:30"
}
```

### POST /refresh

Manual trigger for the discovery pipeline. Returns immediately; the run executes asynchronously.

Response `202`:

```json
{ "run_id": "2026-07-29T09:15:00", "status": "started" }
```

`409` if a run is already in progress.

### GET /runs/latest

Status/report of the most recent discovery run.

```json
{
  "run_id": "...",
  "started_at": "...",
  "finished_at": "...",
  "status": "completed",
  "sources": [
    { "source": "GeM",  "discovered": 130, "new": 10, "updated": 2, "failed": 0 },
    { "source": "CPPP", "discovered": 110, "new": 2,  "updated": 1, "failed": 1 }
  ]
}
```

## Conventions

- All responses JSON; errors follow `{ "detail": "..." }` (FastAPI default).
- Dates in ISO 8601 with timezone.
- Pydantic response models for every endpoint — no untyped dicts.
