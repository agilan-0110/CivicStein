# Design Document: Public Infrastructure Map

## Backend

`app/modules/public/router.py` (`/api/v1/public`, no authentication) and `service.py`.

- Source rows: incidents with status `open` or `closed` (never `merged`) and a centroid.
- Location: centroid rounded to 3 decimals (about 110 m), so a single-report incident does not reveal the reporter's exact position.
- Public_Status derivation: `closed` → resolved; no approved plan → reported; any task awaiting verification and no task in progress → awaiting_verification; any task acknowledged, in progress, rejected or completed → repair_in_progress; otherwise repair_planned.
- Progress: counts of tasks by department name and coarse state (`not_started`, `in_progress`, `done`), excluding notes, assignees and evidence.
- Timeline: reported (incident created), plan approved, closed. Times only, no actors.
- Response models are explicit Pydantic classes with no internal fields; a privacy test serializes every response and searches it for forbidden keys and values.
- Rate limit: in-memory per-IP limiter from the auth throttle module.

## Frontend

- Dependencies: `leaflet@1.9.4`, `react-leaflet@4.2.1` (React 18 peer; v5 needs React 19), `@types/leaflet`.
- `features/public/PublicMap.tsx` (Screens 27 and 28: map plus list/detail panel, stacked on mobile) and `PublicIncidentDetail.tsx` (Screen 29). Circle markers coloured by domain; OpenStreetMap tile URL with attribution; no paid tiles.
- The map component is lazy-loaded so the landing bundle stays small.
