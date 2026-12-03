# Design Document

## Overview

New modules: `app/intelligence/embeddings.py` (lazy ONNX MiniLM), `app/intelligence/correlation/` (`rules.py`, `scoring.py`, `engine.py`) and `app/modules/incidents/` (models, service, router). Migration `0005` enables `postgis` and `vector`, adds a generated `complaints.location` geography column with a GiST index, and creates `complaint_embeddings`, `incidents`, `incident_complaints`, `correlation_candidates` and `incident_events`. Migration `0006` (Phase 3 checkpoint) adds the `merged` incident status and versions embeddings per analysis version; see Phase 3 checkpoint hardening below.

## Architecture

```mermaid
flowchart LR
    F[AI pipeline finalize] -->|same txn| J[(processing_jobs: complaint_correlation)]
    J --> E[embed: MiniLM ONNX, 384-d]
    E --> S[search: PostGIS ST_DWithin + pgvector cosine, time window]
    S --> SC[score: 5 components + evidence + missing]
    SC --> G{grouping rules}
    G -->|same category, strict| A[auto membership + event]
    G -->|eligible| P[proposed candidate]
    P --> H[staff approve / reject with reason]
```

## Components and Interfaces

- **Embeddings.** `fastembed` runs the ONNX export of `sentence-transformers/all-MiniLM-L6-v2` (384-d, L2-normalized) on one thread. Measured locally on 2026-12-03: API import 66 MB, with the model loaded 211 MB working set, 245 MB peak, about 3 ms per text. This fits Render's 512 MB free instance, whereas PyTorch would not. `EMBEDDING_BACKEND=sentence-transformers` is supported if that package is installed. Text normalization: lowercase, collapse whitespace, strip URLs. Tamil script triggers use of the English transcript, then a consented Groq translation; otherwise the embedding is missing.
- **Search.** On PostgreSQL, `ST_DWithin(location, :point, radius + accuracy slack)` and `embedding <=> :vector` restricted to the time window. On SQLite (isolated tests), a bounding box plus haversine and in-Python cosine with identical semantics.
- **Scoring** (`scoring.py`, pure functions):
  - spatial = `1 - d_eff / R` where `d_eff = max(0, d - min(acc_a + acc_b, R / 2))`, 0 beyond R, missing without both coordinates.
  - dependency = max over category pairs of `rule_strength * min(c_a', c_b')` where `c' = min(1, c / 0.8)`. Categories are AI candidates with confidence of at least 0.3 plus local keyword categories (English and Tamil, confidence 0.5). Missing when either side has none.
  - semantic = clip((cos - 0.2) / 0.6, 0, 1), missing without both embeddings.
  - temporal = `1 - dt / W` within window W (default 14 days), else 0.
  - history = min(1, n / 3) for n prior incidents within 2R containing both domains in 365 days; missing when no prior incidents exist nearby.
  - total = sum(w * s for present) / (w_spatial + w_dependency + w_semantic + w_temporal + (w_history if present)).
- **Thresholds** (settings): record 0.30, proposal 0.55 with dependency of at least 0.40, auto-approval 0.80 with same domain, spatial and semantic of at least 0.60, temporal of at least 0.50 and no uncertain category. Auto-approval additionally requires the category confidence gate and the strong-evidence gate described under Phase 3 checkpoint hardening.
- **Rules** (`rules.py`, version `2026.12-r1`): same domain 1.0; water_supply-roads 0.7; water_supply-drainage 0.6; drainage-roads 0.6; drainage-electricity 0.5; drainage-streetlights 0.4; water_supply-electricity 0.3; roads-streetlights 0.2. Each has relation `MAY_RELATE_TO`, a description and conditions; `as_graph_edges()` exports them.
- **Grouping.** Candidates are processed best first. A pair joins the related complaint's incident only if the new complaint is eligible against at least half of that incident's active members. Concurrency: a partial unique index on active memberships and a unique pair index; an IntegrityError rolls back and the job retries, and the rerun sees the existing state.
- **Merge.** Locks both incidents with `SELECT ... FOR UPDATE` on PostgreSQL, sets the source to status `merged` with `merged_into_id`, ends each active source membership and creates the matching membership on the target, then writes events and audit entries. See Phase 3 checkpoint hardening for the exclusions that apply to merged incidents.
- **Reprocess.** Sets `analysis_version += 1`, moves the complaint to `processing` with a history entry, and enqueues `complaint:<id>:pipeline:v<n>`. Pipeline steps reuse any earlier `ok` result and rerun only failed or missing steps under the new version.

| Method | Path | Role |
|---|---|---|
| GET | `/api/v1/staff/overview` | staff |
| GET | `/api/v1/incidents` | staff (scoped) |
| GET | `/api/v1/incidents/{reference}` | staff (scoped) |
| GET | `/api/v1/incidents/{reference}/history` | staff (scoped) |
| POST | `/api/v1/incidents/{reference}/merge` | supervisor (involved) or admin |
| POST | `/api/v1/incidents/{reference}/split` | supervisor (involved) or admin |
| GET | `/api/v1/correlations` | staff (scoped) |
| GET | `/api/v1/correlations/{id}` | staff (scoped) |
| POST | `/api/v1/correlations/{id}/approve` and `/reject` | official (same category) / supervisor / admin |
| POST | `/api/v1/staff/complaints/{reference}/reprocess` | supervisor or admin |

## Data Models

- `complaint_embeddings`: id, complaint_id, analysis_version, model, dims, embedding vector(384), text_sha256, source (`description`, `transcript_en`, `translation_en`), created_at; unique (complaint_id, analysis_version). Migration `0005` as written declares `complaint_id` unique on its own; migration `0006` replaces that with the composite unique constraint.
- `incidents`: id, reference unique, status (`open`, `merged`; `0005` allows only `open`, `0006` adds `merged`), domains JSON, primary_domain, title, centroid_latitude, centroid_longitude, merged_into_id, created_by_type, created_at, updated_at.
- `incident_complaints`: id, incident_id, complaint_id, source, reason, added_by_user_id, created_at, removed_at, removed_reason, removed_by_user_id; partial unique (complaint_id) WHERE removed_at IS NULL.
- `correlation_candidates`: id, complaint_id, related_complaint_id, engine_version, total_score, components JSON, missing JSON, eligible, auto_eligible, cross_category, distance_m, status (`proposed`, `auto_approved`, `approved`, `rejected`, `not_eligible`), decided_by_user_id, decided_at, decision_reason, created_at; unique (complaint_id, related_complaint_id, engine_version).
- `incident_events`: id, incident_id, candidate_id, event_type, actor_type, actor_user_id, reason, detail JSON, created_at.

## Correctness Properties

### Property 1: Score bounds

For any component inputs, every present component and the total are in [0, 1], and adding a missing core signal never increases the total.

**Validates: Requirements 2.2, 2.3**

### Property 2: No proximity-only or text-only grouping

For any pair whose dependency score is zero or missing, or whose spatial score is zero or missing, the pair is never eligible for proposal or auto-approval.

**Validates: Requirements 3.1, 3.2**

### Property 3: Cross-category never auto-approves

For any pair whose best category match is between different domains, the pair is never auto-eligible.

**Validates: Requirements 3.3, 3.4**

### Property 4: Single active membership

For any sequence of correlation runs and decisions, each complaint has at most one active membership.

**Validates: Requirements 3.6**

### Property 5: Auto-approval requires strong independent evidence

For any pair, if any of spatial, semantic or temporal is missing or below its auto-approval threshold, or either complaint's category classification is ambiguous or keyword-only, the pair is never auto-eligible, whatever its shared category and total score.

**Validates: Requirements 3.3, 3.8, 3.9, 3.10**

### Property 6: Merged incidents hold no active members

For any sequence of correlation runs, merges and splits, an incident with status `merged` has no active membership and is never chosen as a join target.

**Validates: Requirements 4.6, 4.7**

## Phase 3 Checkpoint Hardening

- **Auto-grouping eligibility (Req 3.3, 3.8, 3.9).** `auto_eligible` is true only when all of these hold: same domain; total at least `CORRELATION_AUTO_THRESHOLD`; spatial, semantic and temporal each present and at least their auto thresholds (0.60, 0.60, 0.50); for both complaints the matching category comes from the AI classification (not the local keyword fallback), its top confidence is at least `CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE` (default 0.7) and the margin to the second AI candidate is at least `CORRELATION_AUTO_MIN_CATEGORY_MARGIN` (default 0.2; a single candidate counts as margin = its confidence); and the new complaint has no active membership. Dependency of 1.0 from a shared category contributes to the total but never satisfies the gate by itself. Each failed condition is recorded in the candidate's evidence as a reason for human review.
- **Missing semantic (Req 3.10).** When semantic is missing, the pair is eligible for proposal only if spatial > 0 within the radius, dependency at least `CORRELATION_MIN_DEPENDENCY`, temporal > 0 within the window and the total (with semantic counted as zero) reaches the proposal threshold. `auto_eligible` is always false.
- **Merged lifecycle (Req 4.6, 4.7).** Migration `0006` replaces `ck_incidents_status` with `status IN ('open', 'merged')` and adds a check that `status = 'merged'` if and only if `merged_into_id IS NOT NULL`. All active-incident reads filter `status = 'open'`: list default, overview counts, chaining-guard member counts, history-signal counts, join-target lookup and background correlation. The incident detail of a merged incident remains readable to scoped staff and shows `merged_into` for traceability. Merge or split on a merged incident returns `CONFLICT` (409).
- **Embedding versions (Req 1.2, 1.6).** Migration `0006` drops the single-column unique constraint on `complaint_embeddings.complaint_id` and adds `uq_complaint_embeddings_complaint_version (complaint_id, analysis_version)` plus an index on `complaint_id`. The embedder writes `analysis_version` from the complaint at embed time and upserts on the composite key. Search and scoring join `complaint_embeddings.analysis_version = complaints.analysis_version`; a complaint without a current-version row has a missing semantic signal. Earlier rows are kept. The downgrade restores single-column uniqueness only if no complaint has more than one row; otherwise it fails with a clear message rather than deleting data.
- **Single migration.** `0006` contains both the status change and the embedding change. The embedding change is added to `0006` before `0006` is applied to any live database, so no `0007` is needed for this checkpoint.
- **Tracking UI (Req 6.5, 6.6).** The citizen and guest tracking screens render `incident_reference` from the existing authorized complaint response for that complaint only. No new endpoint and no list of related complaints.
- **Live verification (Req 8.3, 8.4).** Opt-in tests under `CIVICSTEIN_LIVE_DB=1` create synthetic departments, users, complaints and incidents inside a transaction that is rolled back, or delete the synthetic rows in teardown when a test needs separate committed connections (concurrency). They check that officials and supervisors only see in-scope incidents and candidates, that two concurrent grouping runs leave exactly one active membership per complaint, and that concurrent decisions, merges and splits serialize on row locks without lost updates.

## Error Handling

`CONFLICT` (409) for decisions on non-proposed candidates, approvals whose complaints already sit in different incidents, active reprocess jobs, self-merge and merge or split on a merged incident; `NOT_FOUND` (404) for out-of-scope resources; `FORBIDDEN` (403) for insufficient role; `TOO_MANY_REQUESTS` (429) for reprocess rate limits; `VALIDATION_ERROR` (422) for missing reasons.

## Testing Strategy

Pure scoring tests and Hypothesis properties; engine tests on SQLite with a deterministic fake embedder; opt-in live PostGIS and pgvector integration tests inside a rolled-back transaction (`CIVICSTEIN_LIVE_DB=1`); API authorization tests; evaluation script against `evaluation/datasets/correlation_pairs_v1.json`; Playwright demo with synthetic water leakage, road damage and waterlogging complaints.