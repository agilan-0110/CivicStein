# Requirements Document

## Introduction

Spec 12 stabilizes CivicStein after Phases 1 to 5: live database validation, live AI provider checks, a synthetic end-to-end scenario through the real API and database, conservative retrieval gating, a security review, browser acceptance checks, repository hygiene and a final regression. No new product features, no paid services and no destructive database operations.

## Requirements

### Requirement 1: Live database validation (REQ-A01)

1. THE verification SHALL confirm the Supabase revision is `0009` and that the expected tables, constraints, PostGIS, pgvector, knowledge chunks and repair tables exist, using read-only queries or always-rolled-back transactions.
2. IF the revision is not `0009`, THEN THE verification SHALL stop the affected live tests and report the migration command.

### Requirement 2: Live AI validation (REQ-A02)

1. THE live checks SHALL call the configured Groq and Gemini providers with synthetic data and SHALL record each step as passed, failed or unavailable; `model_unavailable` SHALL NOT count as a pass.
2. THE results SHALL never be replaced with fake or scripted provider output.

### Requirement 3: Synthetic end-to-end scenario (REQ-A03)

1. THE scenario SHALL submit three clearly labelled synthetic complaints (water leak, road damage, waterlogging) through the real API, run the durable jobs, and drive grouping, intelligence, plan approval, tasks, evidence, verification and closure through the API with database persistence.
2. THE scenario SHALL record every step it could not complete and SHALL deactivate any synthetic staff accounts it created.

### Requirement 4: Retrieval relevance gating (REQ-A04)

1. THE retriever SHALL NOT treat a candidate as usable evidence unless it passes a conservative relevance gate; keyword-only matches SHALL remain usable when enough distinctive query terms match.
2. THE change SHALL be evaluated before and after on the existing retrieval dataset without tuning to that dataset.

### Requirement 5: Security review and cleanup (REQ-A05)

1. THE review SHALL test authorization, department isolation, guest token handling, IDOR, evidence URLs, upload validation, rate limits, prompt injection handling, public map privacy, concurrency and closure gates, and SHALL fix confirmed defects.
2. THE repository SHALL exclude environment files, secrets, private evidence, restricted documents, temporary screenshots, logs, virtual environments and node modules.

### Requirement 6: Acceptance and regression (REQ-A06)

1. THE browser checks SHALL exercise the citizen, staff and public interfaces of the running application and record screens that could not be tested as blocked.
2. THE final regression SHALL run the backend, frontend and opt-in live suites and record actual counts, distinguishing unit, integration, synthetic evaluation and live provider results.
