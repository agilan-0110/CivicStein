# Implementation Plan: Multimodal Verification

## Overview

Queue and worker first, then providers and schemas, then the Pipeline, then tests and live checks.

## Tasks

- [x] 1. Durable queue and worker
  - [x] 1.1 Implement processing job and AI analysis models, atomic claim with lease, retry scheduling and stale-lease recovery
    - _Requirements: 1.1, 1.2, 1.3, 1.5_
  - [x] 1.2 Start the in-process worker from the application lifespan behind `WORKER_ENABLED`
    - _Requirements: 1.5_
  - [x]* 1.3 Write property tests for single claim and bounded retries
    - **Property 1: Single claim**
    - **Property 2: Bounded retries and no rejection**
    - **Validates: Requirements 1.1, 1.3, 5.3**

- [x] 2. Providers and validated outputs
  - [x] 2.1 Implement Groq Whisper, Groq text and Gemini vision clients with timeouts and error mapping
    - _Requirements: 2.1, 2.2, 3.1, 5.2_
  - [x] 2.2 Implement Pydantic output schemas and injection-resistant prompts
    - _Requirements: 3.2, 4.1, 5.1_
  - [x]* 2.3 Write property test for output validation
    - **Property 3: Output validation**
    - **Validates: Requirements 4.1, 5.1**

- [x] 3. Pipeline
  - [x] 3.1 Implement idempotent transcription, vision, classification and finalization steps with consent handling and degradation
    - _Requirements: 1.4, 2.1, 2.2, 3.1, 4.2, 5.3, 5.4, 5.5_
  - [x]* 3.2 Write tests for provider failure, malformed output, idempotency and consent skipping
    - _Requirements: 1.4, 5.1, 5.3, 5.4_

- [x] 4. Verification
  - [x] 4.1 Run live provider checks with synthetic inputs and record results
    - _Requirements: 2.1, 3.1, 4.1_
## Notes

- **Final checkpoint 2026-12-03 (real browser UI, running API with .env keys):** synthetic guest complaint CS-2026-R7WM4ZGT went Received -> Advisory AI review in progress -> Awaiting staff review with AI status `complete`: Whisper transcript, Gemini photo notes, categories Roads 90% and Drainage 40%. The preceding attempt (CS-2026-NT8H3WMY) ended `partial` because one Gemini call returned a non-retryable 4xx that succeeded on repeat; error codes now record the HTTP status (`provider_http_<status>`) and 408/409 are retryable. `gemini-3.5-flash-lite` inference confirmed (HTTP 200) on the free-tier project.

- **Verified 2026-12-03:** live providers on synthetic data: Whisper transcription, Gemini vision (gemini-3.5-flash-lite) and gpt-oss-20b classification all returned schema-valid results; full pipeline run ended `complete` / `awaiting_review`. With stale OS-level keys the browser run correctly degraded to `unavailable` without rejecting any report.

- Tasks marked with `*` are test sub-tasks. External AI calls use synthetic inputs only.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.2"] },
    { "id": 1, "tasks": ["1.2", "2.1", "2.3"] },
    { "id": 2, "tasks": ["1.3", "3.1"] },
    { "id": 3, "tasks": ["3.2"] },
    { "id": 4, "tasks": ["4.1"] }
  ]
}
```