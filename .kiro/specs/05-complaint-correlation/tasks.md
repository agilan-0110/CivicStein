# Implementation Plan: Complaint Correlation

## Overview

Migration and embeddings first, then scoring and engine, then incidents API, then staff screens, then evaluation and verification.

## Tasks

- [x] 1. Storage and embeddings
  - [x] 1.1 Write migration `0005` with PostGIS, pgvector, generated location, GiST index and correlation tables
    - _Requirements: 1.1, 1.2, 3.6_
  - [x] 1.2 Implement lazy local embeddings with Tamil handling and missing-signal recording
    - _Requirements: 1.3, 1.4, 1.5_

- [x] 2. Scoring and engine
  - [x] 2.1 Implement versioned dependency rules and explainable component scoring
    - _Requirements: 2.1, 2.2, 2.3, 2.4_
  - [x] 2.2 Implement candidate search, grouping rules, chaining guard and idempotent persistence
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7_
  - [x]* 2.3 Write property tests for score bounds, proximity-only, cross-category and single membership
    - **Property 1: Score bounds**
    - **Property 2: No proximity-only or text-only grouping**
    - **Property 3: Cross-category never auto-approves**
    - **Property 4: Single active membership**
    - **Validates: Requirements 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.6**

- [x] 3. Pipeline integration and reprocessing
  - [x] 3.1 Enqueue correlation jobs from finalize and add versioned reprocessing
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 4. Incidents API
  - [x] 4.1 Implement incident, candidate, decision, merge, split, history and overview endpoints with scoped authorization
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 6.1, 6.2, 6.3, 6.4, 6.5_
  - [x]* 4.2 Write authorization, privacy, concurrency, idempotency and reprocessing tests
    - _Requirements: 3.6, 5.2, 5.3, 6.2, 6.3, 6.4_

- [x] 5. Staff screens
  - [x] 5.1 Implement Screens 14, 15, 16 and 21 on the real API
    - _Requirements: 7.1, 7.2_

- [x] 6. Evaluation and verification
  - [x] 6.1 Build the synthetic dataset and evaluation script and record actual metrics
    - _Requirements: 8.1, 8.2_
  - [x] 6.2 Run regression, live migration, live PostGIS and pgvector checks and the Playwright demo
    - _Requirements: 1.1, 7.1_

- [ ] 7. Phase 3 checkpoint hardening
  - [x] 7.1 Tighten auto-grouping eligibility and missing-semantic handling (a, b)
    - Require spatial, semantic and temporal each present and above auto thresholds; add category confidence (≥ 0.7) and margin (≥ 0.2) settings; keyword-only categories never auto-approve; missing semantic is proposal-only when spatial, dependency and temporal meet proposal criteria
    - Add tests for Property 5 and the missing-semantic rule
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.8, 3.9, 3.10_
  - [x] 7.2 Enforce merged incident lifecycle with migration 0006 (c)
    - Create migration `0006`: allow status `merged`, add status/merged_into_id consistency check; set `merged` on merge, move all active memberships, exclude merged incidents from active queries, overview counts, chaining guard, history counts, candidate joining and background correlation; 409 on merge or split of a merged incident
    - Add tests for Property 6
    - _Requirements: 4.3, 4.4, 4.6, 4.7, 3.5, 3.7_
  - [x] 7.3 Version embeddings per analysis version (d)
    - Extend migration `0006` (before it is applied live) to replace unique `complaint_id` with unique (complaint_id, analysis_version); record analysis_version on write; score with the current-version embedding only; retain earlier rows
    - _Requirements: 1.2, 1.5, 1.6, 5.2_
  - [x] 7.4 Show authorized incident reference in citizen and guest tracking (e)
    - _Requirements: 6.4, 6.5, 6.6_
  - [x] 7.5 Verify scope filters, concurrency and row locks on live PostgreSQL (f)
    - Opt-in `CIVICSTEIN_LIVE_DB=1`; synthetic data in rolled-back transactions or cleaned-up synthetic rows; apply migration `0006` live
    - _Requirements: 3.6, 6.2, 8.3, 8.4_
  - [-] 7.6 Rerun regression and evaluation, record truthful outcomes
    - _Requirements: 8.2, 8.5_

## Notes

- Tasks marked with `*` are test sub-tasks. All demonstration and evaluation data is synthetic.
- Group 7 ordering: 7.3 depends on 7.2 so that both schema changes land in one migration `0006` before it is applied live, and on 7.1 because both edit `engine.py`. 7.5 applies `0006` live and depends on 7.1 to 7.4; 7.6 runs last.
- The staff Playwright approval flow remains unrun (blocked: the agent cannot access the local staff credentials file, and the user chose to skip it). All other group 7 verification was run; see `docs/KIRO_USAGE.md`.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1"] },
    { "id": 1, "tasks": ["1.2", "2.2"] },
    { "id": 2, "tasks": ["2.3", "3.1"] },
    { "id": 3, "tasks": ["4.1"] },
    { "id": 4, "tasks": ["4.2", "5.1", "6.1"] },
    { "id": 5, "tasks": ["6.2"] },
    { "id": 6, "tasks": ["7.1", "7.2", "7.4"] },
    { "id": 7, "tasks": ["7.3"] },
    { "id": 8, "tasks": ["7.5"] },
    { "id": 9, "tasks": ["7.6"] }
  ]
}
```