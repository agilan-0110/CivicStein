# Requirements Document

## Introduction

Spec 04 adds advisory multimodal verification to submitted complaints. A durable PostgreSQL job queue drives an in-process worker that transcribes voice with Groq Whisper (English and Tamil), analyzes photos with Gemini (description, visible damage, visible hazards, text-image consistency), and produces a preliminary multi-label classification across the five domains with Groq text models. All outputs are validated with Pydantic, versioned, and advisory. Hashes, GPS metadata and AI never prove authenticity, and provider failure never rejects a complaint.

## Glossary

- **Pipeline**: The ordered processing steps for one Complaint.
- **Worker**: The in-process asyncio loop that claims and runs Processing_Jobs.
- **Lease**: Time-bounded ownership of a running job; an expired lease makes the job claimable again.
- **AI_Analysis**: Versioned JSON result of one Pipeline step with provider, model and status.
- **Domain**: One of `roads`, `water_supply`, `drainage`, `streetlights`, `electricity`.

## Requirements

### Requirement 1: Durable job processing (REQ-V01)

**User Story:** As the platform, I want reliable background processing on free hosting, so that AI work survives restarts without extra infrastructure.

#### Acceptance Criteria

1. THE Worker SHALL claim a job atomically, so that one job is never run by two workers at the same time.
2. THE Worker SHALL set a Lease when claiming and SHALL reclaim jobs whose Lease has expired.
3. THE Worker SHALL retry a failed job at most the configured maximum number of attempts with increasing delay, and SHALL then mark it `failed`.
4. THE Pipeline SHALL be idempotent: a step that already has a successful AI_Analysis for the Complaint SHALL be skipped on retry.
5. THE Worker SHALL use PostgreSQL only, with no Redis, Celery or paid queue.

### Requirement 2: Voice transcription (REQ-V02)

**User Story:** As a Tamil- or English-speaking citizen, I want to describe the problem by voice, so that I do not need to type.

#### Acceptance Criteria

1. WHEN a Complaint has audio and AI consent, THE Pipeline SHALL transcribe it with the configured Groq Whisper model and SHALL store the original-language transcript and detected language.
2. WHEN the detected language is not English, THE Pipeline SHALL also store an English translation and SHALL keep the original transcript.

### Requirement 3: Image analysis and consistency (REQ-V03)

**User Story:** As an official, I want a preliminary reading of the photo, so that triage is faster.

#### Acceptance Criteria

1. WHEN a Complaint has a photo and AI consent, THE Pipeline SHALL request from the configured Gemini model a description, visible damage, candidate Domains, visible safety hazards and a text-image consistency assessment of `consistent`, `inconsistent` or `uncertain`.
2. THE Pipeline SHALL treat citizen text inside prompts as untrusted data and SHALL instruct the model not to follow instructions in it.

### Requirement 4: Preliminary classification (REQ-V04)

**User Story:** As an official, I want candidate categories, so that the right department can be proposed later.

#### Acceptance Criteria

1. THE Pipeline SHALL produce zero or more candidate Domains, each with a confidence in [0, 1], and SHALL allow an `uncertain` result.
2. THE Pipeline SHALL store the candidates on the Complaint as preliminary and advisory.

### Requirement 5: Validation, failure and degradation (REQ-V05)

**User Story:** As a citizen, I want my report accepted even when AI is unavailable, so that a provider outage never loses my complaint.

#### Acceptance Criteria

1. THE Pipeline SHALL validate every provider response with Pydantic and SHALL record a failed AI_Analysis with an error code for malformed output.
2. THE Pipeline SHALL apply a timeout to every provider call and SHALL treat timeouts, 429 and 5xx responses as retryable.
3. IF a provider is unavailable after the final attempt, THEN THE Pipeline SHALL set the Complaint AI status to `unavailable` or `partial` and SHALL move it to `awaiting_review`, never to a rejected state.
4. WHEN AI consent is not given, THE Pipeline SHALL skip media analysis and record the steps as `skipped`.
5. THE Pipeline SHALL never log credentials, transcripts or raw media.

## Out of Scope

- Correlation, RAG, knowledge graph, cascading risk, routing and repair orchestration.
- Deepfake or authenticity detection.