# Implementation Plan: Citizen Reporting

## Overview

Backend first (models, migration, media validation, storage, service, router), then the citizen screens, then verification.

## Tasks

- [x] 1. Data model and migration
  - [x] 1.1 Create complaint, evidence and status history models and migration `0004` (with Spec 04 tables)
    - _Requirements: 1.8, 4.4, 5.1, 5.2_

- [x] 2. Media validation and evidence storage
  - [x] 2.1 Implement content-based photo and audio validation, SHA-256 and dHash
    - _Requirements: 4.1, 4.2, 4.3, 4.5_
  - [x] 2.2 Implement the private Supabase evidence store and in-memory test store
    - _Requirements: 4.4, 4.6, 3.4_
  - [x]* 2.3 Write property test for content-based validation
    - **Property 2: Content-based upload validation**
    - **Validates: Requirements 4.2, 4.3**

- [x] 3. Reporting service and API
  - [x] 3.1 Implement submission with cleanup, guest credential issuance, duplicates and rate limiting
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.9, 1.10, 2.1, 2.2, 4.6_
  - [x] 3.2 Implement detail, history, list and signed evidence URL endpoints with owner and guest authorization
    - _Requirements: 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 5.3_
  - [x]* 3.3 Write authorization, IDOR, validation, duplicate and cleanup tests
    - _Requirements: 1.4, 1.9, 2.4, 3.2, 4.3, 4.5, 4.6_
  - [x]* 3.4 Write property tests for guest credential isolation and reference format
    - **Property 1: Guest credential isolation**
    - **Property 3: Reference format and uniqueness**
    - **Validates: Requirements 1.7, 2.2, 2.4, 3.2**

- [x] 4. Citizen screens
  - [x] 4.1 Fix multipart requests in the API client and add an upload helper with progress
    - _Requirements: 6.4, 6.6_
  - [x] 4.2 Implement Screens 06 to 10 as one in-memory reporting flow with camera, microphone and geolocation
    - _Requirements: 6.1, 6.2, 6.3, 6.4_
  - [x] 4.3 Implement Screens 11 and 12, enable reporting on Screen 05 and guest entries on the citizen login page
    - _Requirements: 6.1, 6.5_

- [x] 5. Verification
  - [x] 5.1 Run backend and frontend checks, live migration and Playwright reporting tests
    - _Requirements: 1.7, 2.4, 6.1_
## Notes

- **Verified 2026-12-03:** backend 218 passed (82% coverage); frontend 33 Vitest tests, type-check, lint and build pass; live migration 0004 = head; Playwright 13/13 (guest, denied-permission safety exception, citizen, IDOR).

- Tasks marked with `*` are test sub-tasks. Live checks use synthetic or consented media only.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1"] },
    { "id": 1, "tasks": ["2.2", "2.3"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["3.2", "4.1"] },
    { "id": 4, "tasks": ["3.3", "3.4", "4.2"] },
    { "id": 5, "tasks": ["4.3"] },
    { "id": 6, "tasks": ["5.1"] }
  ]
}
```