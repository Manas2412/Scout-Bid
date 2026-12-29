# 05 — Standard Tender Schema

Every connector MUST return exactly this JSON object. No custom schemas, no extra fields, no missing keys. Validated with Pydantic before entering the deduplication engine.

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

## Field Definitions

| Field           | Type          | Required | Description |
|-----------------|---------------|----------|-------------|
| source          | str           | yes      | Portal identifier: `"GeM"` or `"CPPP"` |
| tender_id       | str           | yes      | Portal's unique tender identifier (e.g., `GEM2026001234`) |
| title           | str           | yes      | Tender title, whitespace-normalized |
| department      | str           | no*      | Issuing department |
| organisation    | str           | no*      | Issuing organisation/ministry |
| estimated_value | str           | no*      | As published; keep raw string (currency formats vary) |
| published_date  | str (ISO 8601)| yes      | Date tender was published |
| closing_date    | str (ISO 8601)| no*      | Bid submission deadline |
| last_updated    | str (ISO 8601)| yes      | Last modification on the portal (corrigendum date if any, else published_date) |
| status          | str           | yes      | `"New"`, `"Updated"`, or `"Existing"` — set by dedup engine, not connectors |
| tender_url      | str (URL)     | yes      | Link to the tender page |
| document_url    | str (URL)     | no*      | Link to tender document download |

\* Optional fields default to `""` — never `null`, never omitted.

## Rules

- Uniqueness: `(source, tender_id)` — enforced at the database level.
- Dates: normalize all portal date formats to ISO 8601 (`YYYY-MM-DD` or full timestamp with `+05:30`).
- `content_hash` (stored, not part of connector output) is computed over this JSON **excluding** `last_updated` and `status`.
- Connectors set `status` to `""`; the deduplication engine assigns the final value.
- Schema changes require updating: the Pydantic model, this document, `CLAUDE.md` §4, DB model, and all connector tests — in one commit.
