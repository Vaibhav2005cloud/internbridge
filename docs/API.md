# InternBridge API v1

The read-only API is public and returns JSON. It exposes only open internships whose deadlines have not
passed and whose employer accounts are active. All timestamps are UTC; `created_at` uses ISO 8601 with a
`Z` suffix.

## List internships

`GET /api/v1/internships`

Supported query parameters:

| Parameter | Description |
|---|---|
| `q` | Search title, description, requirements, and employer name |
| `location` | Partial location match |
| `sector` | Exact industry sector |
| `mode` | `onsite`, `remote`, or `hybrid` |
| `min_weeks`, `max_weeks` | Duration bounds from 1 to 52 weeks |
| `paid` | `yes` for paid listings or `no` for unpaid listings |
| `sort` | `newest` (default), `deadline`, or `stipend` |
| `page` | One-based page number; defaults to 1 |
| `per_page` | Results per page from 1 to 50; defaults to 9 |

Successful responses contain a `data` array of internship objects and a `pagination` object with `page`,
`per_page`, `total`, `pages`, `has_next`, and `has_prev`.

Each object has `id`, `title`, `company` (`name` and `sector`), `description`, `requirements`, `location`,
`mode`, `duration_weeks`, `stipend`, `openings`, `deadline`, and `created_at`.

Invalid pagination values return HTTP 400 with `{"error": "..."}`. Empty result sets return HTTP 200 with an
empty `data` array.

## Internship detail

`GET /api/v1/internships/{internship_id}`

Returns `{"data": <internship object>}`. Missing, closed, expired, removed, or employer-inactive listings
return HTTP 404 with `{"error": "Internship not found"}`.

## Health

`GET /health` checks database connectivity. It returns HTTP 200 with `{"status": "ok"}` when healthy and
HTTP 503 with `{"status": "unhealthy", "dependency": "database"}` when the database check fails.

## Request IDs

Every response includes `X-Request-ID`. A syntactically safe incoming `X-Request-ID` is echoed; otherwise a
new random ID is generated. Request logs are JSON and use the registered route pattern rather than raw URL
paths, avoiding logging reset tokens or other path values.
