# How Kiro was used on CivicStein

This file records actual usage only. Work done by other tools is attributed separately.

## Steering

All five files in `.kiro/steering/` (`product`, `tech`, `structure`, `security`, `ai-intelligence`) were
always-included context for every Kiro session. They drove concrete decisions, for example:
PostgreSQL-only rate limiting (no Redis), the 256-bit guest credential, no fabricated metrics in the UI,
and the "simulated workflow" disclaimers.

## Specifications

| Spec | Files | How it was produced |
|---|---|---|
| 01 Project foundation | `.kiro/specs/01-project-foundation/` | Requirements, design and tasks written by Kiro, revised several times after user review. |
| 02 Hybrid authentication | `.kiro/specs/02-hybrid-authentication/` | Generated with Kiro's requirements-first spec workflow (requirements, then design, then tasks), each validated with the spec format checker. |

## Implementation (Spec 02, Phase 1)

Kiro implemented the backend and frontend from `tasks.md`. In this session the dedicated
spec-task executor refused dispatch, so the Kiro agent implemented the tasks directly through the shell.
Task statuses in `tasks.md` were then updated to match what was actually built and verified.

## Property-based testing

`backend/tests/test_auth_properties.py` implements the 13 correctness properties from the design with
Hypothesis. Property 12 (log redaction) found a real gap: `activation_link` values were not redacted
in logs. The redaction list was fixed and the property now passes.

## Hooks

No Kiro hooks were configured (`.kiro/hooks/` is empty).

## Verification results (December 2026)

| Check | Result |
|---|---|
| Backend `pytest --cov=app` | 178 passed, 0 failed, 0 skipped; 86 % line coverage |
| Frontend `type-check`, `lint`, `test`, `build` | all pass; 22 Vitest tests |
| Live migration (`scripts/verify_migration.py --live`, run by the user) | revision 0003 equals head; five departments once; expected tables present; no out-of-scope tables |
| Live auth against Supabase (real app, in-process ASGI client) | 14/14 checks: register, duplicate rejection, wrong password, login, cookie flags, `/auth/me`, profile update, admin 403, refresh rotation, CSRF rejection, logout, post-logout rejection |

## Contributions from other tools

- **Google Antigravity / Stitch:** produced the 32 approved screen designs, the Graphite & Lime design
  system and `docs/design/` (manifest and correction backlog).
- **OpenAI Codex:** earlier backend foundation debugging (Alembic URL interpolation, configuration and
  logging hardening, regression tests in commits before Spec 02).

## Known limitations

- Browser-level end-to-end testing was not run, because this Kiro environment cannot start long-running
  servers. The live auth check used the real FastAPI app and Supabase through an in-process HTTP client,
  sending the same requests the frontend client sends.
- Account recovery by email is not implemented (no email service under the zero-cost constraint).
- Two tabs refreshing at the same instant can trip refresh-token reuse detection and sign the user out.

## Phase 2: citizen reporting and multimodal verification (Specs 03 and 04)

- **Specs:** `.kiro/specs/03-citizen-reporting/` and `.kiro/specs/04-multimodal-verification/`, written in the requirements, design, tasks order and checked with the spec format validator.
- **Implementation:** done directly by the Kiro agent through the shell (the spec-task executor was unavailable), then `tasks.md` statuses and notes were updated to match.
- **Property-based tests (Hypothesis):** guest credential isolation, content-based upload validation, reference format and uniqueness, classification output validation, single job claim under concurrency (`backend/tests/test_reporting_properties.py`).
- **Provider check before choosing models:** `gemini-2.5-flash-lite` is listed by the models endpoint but returns 404 for new projects, so `gemini-3.5-flash-lite` is the default. Groq `whisper-large-v3` and `openai/gpt-oss-20b` were confirmed available.
- **Bugs found by verification:** the pinned `storage3` SDK cannot parse current bucket metadata, so bucket checks use the REST API directly; a stale OS-level `GROQ_API_KEY` / `GEMINI_API_KEY` made the running API fail every AI call with `provider_auth` while reports were still accepted and moved to `awaiting_review`.

| Check | Result |
|---|---|
| Backend `pytest --cov=app` | 218 passed, 0 failed; 82% line coverage |
| Frontend | type-check, lint, build pass; 33 Vitest tests |
| Live migration (`verify_migration --live`) | revision 0004 = head; five departments; Phase 2 tables present; no Phase 3 tables |
| Live provider run, synthetic photo and speech | Supabase private storage round trip OK; transcription OK; vision OK; classification OK; full pipeline `complete` in 5.7 s |
| Playwright (Edge, fake camera, microphone, GPS) | 13/13: guest report, tracking, signed URLs, guest isolation, no credential in URLs or storage, denied-permission safety exception, citizen report and history, cross-citizen IDOR |

Limitations: the browser run used the API with stale AI keys, so AI showed as unavailable there; the AI results above come from the live pipeline run. Account claiming of guest reports, map-based location picking and PostGIS indexes are not part of this phase.

### Phase 2 final checkpoint

- Stale Windows user-level `GROQ_API_KEY` / `GEMINI_API_KEY` were removed (values never printed) and the API was restarted, so it reads the `.env` keys.
- Real browser UI, synthetic guest complaint with live camera, voice and GPS: CS-2026-R7WM4ZGT reached `awaiting_review` with AI status `complete` (transcript, photo notes, Roads 90%, Drainage 40%). One earlier attempt ended `partial` after a transient non-retryable Gemini 4xx; provider errors now record the HTTP status code.
- `gemini-3.5-flash-lite` inference returned HTTP 200 on the free-tier project.
- Final regression: backend 227 passed, 82% coverage; frontend type-check, lint, build pass, 33 Vitest tests.
