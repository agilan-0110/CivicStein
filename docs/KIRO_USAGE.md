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

## Phase 3: complaint correlation (Spec 05)

- **Spec:** `.kiro/specs/05-complaint-correlation/` (requirements, design, tasks), written in that order. The design records the measured embedding memory footprint that led to choosing fastembed (ONNX) instead of PyTorch.
- **Task orchestration:** each task from 1.1 to 6.2 was dispatched by the Kiro orchestrator to a separate spec-task-execution sub-agent, one task per sub-agent. The order followed the dependency waves in `tasks.md`.
- **Steering applied:** the correlation weights (30/30/25/10/5) and the 100 m radius come from `ai-intelligence.md`. "Missing history is not negative evidence" became the denominator rule. "Cross-category matches require human approval" became the auto-grouping guard. `security.md` drove the coordinate rounding and the rule that responses never include reporter identity or evidence links.
- **Property-based tests (Hypothesis):** score bounds, no proximity-only or text-only grouping, no cross-category auto-approval, and single active membership (design Properties 1 to 4).
- **Bugs found by the live check (task 6.2):** the opt-in live test had two test-side bugs. It compared `pg_attribute.attgenerated` (PostgreSQL `"char"`, returned as bytes) with a string. Its synthetic guest rows also lacked the `tracking_binding` required by `ck_complaints_guest_binding`. Both were fixed in `tests/test_correlation_live.py`. No production code changed.

| Check (task 6.2, 2026-12-03) | Result |
|---|---|
| Backend `pytest --cov=app` | 316 passed, 2 skipped (opt-in live DB and real-model tests), 0 failed; 82% line coverage |
| Frontend | 47 Vitest tests pass; type-check, lint and build pass |
| Live migration | `alembic upgrade head` 0004 → 0005 on Supabase; `verify_migration --live`: revision 0005 = head, five departments, Phase 3 tables present, no Phase 4+ tables |
| Live PostGIS and pgvector (`CIVICSTEIN_LIVE_DB=1`, rolled-back transaction) | 1 passed: generated geography column, GiST index, `vector(384)`, ST_Distance, cosine `<=>`, engine search and an idempotent auto-grouping |
| Real MiniLM embeddings (`CIVICSTEIN_REAL_EMBEDDINGS=1`) | 1 passed (384-d, semantic ordering) |
| Playwright citizen part (Edge, fake camera and GPS, synthetic) | 3 guest reports (water leak, road damage, waterlogging, within about 30 m) submitted through the UI; AI `complete` for all three. The worker auto-grouped road damage and waterlogging into one incident. The advisory classifications were Roads 95% / Drainage 60% and Drainage 90% / Roads 30%. Both reports therefore carry a confident Drainage candidate, which satisfies the same-category rule; the score breakdown was not inspected because staff access was blocked. The water leak was not grouped automatically, as expected for a cross-category pair. Guest responses showed only the incident reference |
| Playwright staff approval | NOT RUN (BLOCKED): both local servers responded, but the staff credentials file the harness reads was not present on three checks, so no staff sign-in was attempted. The harness can now reuse the three synthetic complaints above instead of submitting new ones |

Limitations: all three demo photos came from the same fake camera frame, so each one is flagged as a possible duplicate. Correlation results are measured on synthetic data only.

### Phase 3 final checkpoint

- **Spec extension:** spec 05 was extended with group 7 (tasks 7.1 to 7.6) through the Kiro spec workflow. Each task was executed by a separate spec-task-execution sub-agent.
- **Changes:**
  - Auto-grouping is stricter. Both complaints need a top AI category with confidence of at least 0.7 and a margin of at least 0.2 over the second candidate, plus independent spatial, semantic and temporal evidence above the auto thresholds. Keyword-only categories never auto-approve.
  - A pair with a missing semantic signal can only become a proposal for human review, never an automatic grouping.
  - Incidents now have a `merged` status, enforced by migration `0006`. Merged incidents are excluded from active queries, counts, the chaining guard and background correlation; merging or splitting a merged incident returns 409.
  - Embeddings are stored per analysis version (unique on complaint and analysis version); scoring uses only the current-version embedding and earlier rows are retained.
  - The authorized incident reference is shown in the citizen and guest tracking UI.
- **Live results:** migration `0006` applied to Supabase; `verify_migration` 8/8 checks passed. Live tests (`CIVICSTEIN_LIVE_DB=1`) 5/5 passed, covering scope filters, merged-incident exclusion, concurrent approval, concurrent correlation and row locks. These tests found a PostgreSQL deadlock (`40P01`) under concurrent correlation; it is now handled as a retryable conflict.
- **Demo data:** the demo incident `INC-2026-5V6EKXAV` was auto-grouped under the earlier, looser rule (a shared secondary Drainage category). It is left in place as historical synthetic data.
- **Staff Playwright approval flow:** NOT RUN (BLOCKED). The environment safety policy prevents the agent from accessing the local credentials file, and the user chose to skip this check. The script `correlation.e2e.mjs` (kept outside the repository) supports `STAFF_REUSE` for a later run.

| Check (task 7.6, 2026-12-03) | Result |
|---|---|
| Backend `pytest --cov=app` (AI keys unset) | 353 passed, 6 skipped, 0 failed; 85% line coverage. Skipped: the five `test_correlation_live.py` tests (need `CIVICSTEIN_LIVE_DB=1`) and `test_real_minilm_model_is_384d_and_semantic` (needs `CIVICSTEIN_REAL_EMBEDDINGS=1`) |
| Frontend | 51 Vitest tests in 8 files pass; type-check, lint and build pass |
| Evaluation, MiniLM (synthetic) | Engine P 1.000, R 0.886, F1 0.940 (39/0/34/5); 14 auto-eligible, 0 unrelated, 0 cross-category. Identical to the earlier run |
| Evaluation, fake embedder (synthetic) | Engine P 0.972, R 0.795, F1 0.875 (35/1/33/9); 2 auto-eligible. Identical metrics to the earlier run |
