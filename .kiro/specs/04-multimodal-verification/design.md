# Design Document

## Overview

`backend/app/intelligence/` holds provider clients (`providers.py`), Pydantic output schemas (`schemas.py`), prompts (`prompts.py`) and the Pipeline (`pipeline.py`). `backend/app/workers/jobs.py` implements the PostgreSQL queue and the in-process worker started from the FastAPI lifespan when `WORKER_ENABLED` is true.

## Architecture

```mermaid
flowchart LR
    J[(processing_jobs)] -- claim with lease --> W[Worker]
    W --> T[Groq Whisper: transcribe / translate]
    W --> V[Gemini: vision + consistency]
    W --> C[Groq gpt-oss: classification]
    T & V & C --> A[(ai_analyses, versioned)]
    A --> CP[complaints.preliminary_categories, ai_status, status]
```

## Components and Interfaces

- **Claim**: select the oldest eligible job (`queued` with `run_after <= now`, or `running` with expired lease), then `UPDATE ... SET status='running', lease_expires_at=..., attempts=attempts+1 WHERE id=:id AND <same eligibility>`; rowcount 1 means the job is ours. This conditional update is atomic on PostgreSQL and SQLite.
- **Retry**: `RetryableProviderError` reschedules with `run_after = now + 30 s * 2^(attempts-1)` until `max_attempts` (default 3). Other errors fail the step, not the job.
- **Idempotency**: each step checks for an existing `ok` AI_Analysis of its kind; unique job `idempotency_key = complaint:<id>:pipeline:v1`.
- **Providers**: `httpx.AsyncClient` with a 30 s timeout. Groq `audio/transcriptions` and `audio/translations` (`verbose_json`), Groq `chat/completions` with `response_format=json_object`, Gemini `generateContent` with inline image and `responseMimeType=application/json`. Models are settings: `GROQ_TRANSCRIPTION_MODEL=whisper-large-v3`, `GROQ_TEXT_MODEL=openai/gpt-oss-20b`, `GEMINI_VISION_MODEL=gemini-3.5-flash-lite`. Availability was checked on 2026-12-03: `gemini-2.5-flash-lite` is listed by the models endpoint but returns 404 for new projects.
- **Final step**: sets `ai_status` (`complete`, `partial`, `unavailable`, `skipped`), stores candidates, and moves the Complaint to `awaiting_review` with a Status_History entry.

## Data Models

- `processing_jobs`: id, kind, complaint_id, status (`queued`/`running`/`succeeded`/`failed`), attempts, max_attempts, run_after, lease_expires_at, last_error_code, idempotency_key (unique), created_at, updated_at.
- `ai_analyses`: id, complaint_id, kind (`transcription`/`vision`/`classification`), version, status (`ok`/`failed`/`skipped`), provider, model, result (JSONB), error_code, created_at; unique (complaint_id, kind, version).

## Correctness Properties

### Property 1: Single claim

For any number of concurrent claim attempts on one eligible job, exactly one succeeds.

**Validates: Requirements 1.1**

### Property 2: Bounded retries and no rejection

For any sequence of provider failures, the job runs at most `max_attempts` times and the Complaint always ends in `awaiting_review`, never rejected.

**Validates: Requirements 1.3, 5.3**

### Property 3: Output validation

For any provider response body, the stored classification is either a schema-valid result with confidences in [0, 1] and known Domains, or a failed AI_Analysis with an error code.

**Validates: Requirements 4.1, 5.1**

## Error Handling

Error codes stored on AI_Analysis: `provider_timeout`, `provider_rate_limited`, `provider_error`, `provider_auth`, `malformed_output`, `media_unavailable`, `not_configured`.

## Testing Strategy

Fake providers (success, timeout, 429, malformed JSON) drive pytest and Hypothesis tests on SQLite. A live script runs each provider once with synthetic inputs: a generated road image, a Windows speech-synthesis English clip and synthetic text.