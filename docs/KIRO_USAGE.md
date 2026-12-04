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

## Phase 4: knowledge base, root cause hypotheses, cascading risks and priority (Specs 06 and 07)

- **Specs:** `.kiro/specs/06-knowledge-rag-graph/` and `.kiro/specs/07-root-cause-risk-priority/` (requirements, design, tasks).
- **How the work ran:** the earlier Phase 4 session dispatched tasks to spec-task-execution sub-agents. Several of those runs aborted, which left `reasoning/context.py`, `reasoning/evidence.py` and the new property tests unfinished. The remaining work (Spec 07 tasks 2.2, 4.1, 4.2 and 5.1, plus Spec 06 task 5.1) was then done directly in a regular Kiro agent chat, with no sub-agents. The user ran migrations `0007`/`0008` and the document ingestion separately.
- **Steering applied:** `ai-intelligence.md` set the retrieval-plus-graph pipeline, the rule that retrieved text is untrusted data, and the rule that the model abstains when evidence is insufficient. It also set the priority weights (25/25/20/10/10/5/5) and the critical safety override. `security.md` set what the model may receive: no media, and complaint text only with consent. It also requires that model output cannot change workflow state and that graph and citation responses stay inside the staff member's scope.
- **Completed in this session:**
  - `reasoning/service.py` (`run_incident_intelligence`): superseded check, sanitized context, retrieval and graph evidence, deterministic priority, Groq JSON reasoning through `AIProviders.reason_incident`, Citation_Validator, then `complete`, `insufficient_evidence`, `provider_failed` or `failed`, all in one transaction. The worker placeholder `_defer_intelligence_job` was replaced with `_run_intelligence_job`, which reuses the existing retries and backoff.
  - Staff API `intelligence_router.py` with summary, hypotheses, risks, priority, graph, citations, history and generate. Generate requires a reason, writes an audit row, returns 409 while a job is active and 429 when the hourly limit is reached. The overview gained priority band and analysis state counts, and the incident list gained `sort=priority`.
  - Frontend (Screens 14 and 16 to 20): summary panel in the incident detail page, a tabbed intelligence workspace, an interactive `@xyflow/react@12.12.1` graph (peer `react >=17` checked with `npm view` before install, lazy-loaded chunk), evidence and citation cards, hypotheses, conditional risks and the priority breakdown.
- **Bug found by a property test:** Property 1 (sanitized Observations) failed because the test listed coordinates such as `0.0` as secrets, and that string also occurs in ordinary fields. The fix changed the test to treat only precise coordinates (more than 4 decimals) as secrets. No production code changed.

| Check (Phase 4, 2026-12-03) | Result |
|---|---|
| Live database state (read-only query) | Alembic revision `0008`; 12 knowledge documents `ingested`; 6,323 chunks |
| Graph excerpt verification (inside the test suite) | 45/45 engineering edges verified, no shortfall below 30 |
| Backend `pytest` (full suite) | 573 passed, 9 skipped, 0 failed. Skipped: opt-in live DB, real-embedding and live-LLM tests |
| New backend tests | `test_intelligence_service.py` 19, `test_intelligence_api.py` 8 (including Property 17), `test_evaluate_intelligence.py` 1; Properties 1, 2 and 6 in `test_intelligence_properties.py` |
| Frontend | 69 Vitest tests in 10 files pass (including Property 18, graph layout, 100 seeded iterations); type-check, lint and build pass |
| Retrieval evaluation (Spec 06 5.1), 26 queries + 5 negatives, live Supabase | Hybrid R@5 0.538, R@6 0.615, MRR 0.373; vector R@6 0.577; keyword R@6 0.385; source hit@6 0.885 for all three. Negative queries correctly returned insufficient evidence for 0/5 (hybrid), 2/5 (vector) and 2/5 (keyword) |
| Intelligence evaluation, fake mode (scripted adversarial provider, live retrieval) | 5 synthetic cases: 4 complete, 1 insufficient evidence (unrelated noise report). Expected nodes matched 5/5, candidate risk paths valid 5/5, priority within bounds, override outcomes as expected 5/5, unsupported measurement sentences all removed, injection text stayed fenced. Citation validity 0.432 and hypothesis support 0.5 measure removals of refs that the scripted provider invents on purpose |
| Intelligence evaluation, live mode | NOT RUN. Command: `.venv\Scripts\python.exe scripts\evaluate_intelligence.py --mode live` |
| Live Groq test (`tests/test_intelligence_live.py`) | NOT RUN (opt-in). Command from `backend/`: `$env:CIVICSTEIN_LIVE_LLM = "1"; .venv\Scripts\python.exe -m pytest tests/test_intelligence_live.py -v -s` |
| Staff Playwright flow for the intelligence screens | NOT RUN |

Findings and limitations:
- Hybrid retrieval does not abstain on unrelated or injection-style queries. It returned 3 to 6 chunks for each negative query, because a chunk passes if it clears either the vector gate or the keyword gate. Retrieval alone therefore never makes a result `insufficient_evidence`. In the intelligence evaluation, the unrelated case abstained only because no graph node matched and its query terms matched no chunk. Thresholds were not tuned in this session.
- Tamil-script queries retrieved no labelled chunk (0/2). This is expected because the English sources are embedded with an English-oriented model, and the pipeline keeps Tamil text out of the retrieval query. Romanized mixed queries reached 1/2 with hybrid.
- Relevance labels are the chunk ids cited by verified graph edges. A neighbouring chunk from the same source counts as a miss, so recall is a lower bound; source hit@6 (0.885) is the looser measure.
- All evaluation data is synthetic. The scripted provider measures the validator, not model quality.

## Phase 5: department tasks, repair orchestration, verified closure and public map (Specs 08, 09 and 10)

- **Specs:** `.kiro/specs/08-department-tasks/`, `09-repair-orchestration/` (shared design for 08 and 09) and `10-public-map/`. Spec 11 (SLA) was not created; a minimal computed SLA indicator is part of Spec 08 Requirement 4.
- **How the work ran:** directly in a regular Kiro agent chat with file editing and the terminal, no sub-agents. The session stopped once mid-way (after the backend tests passed); it resumed from the saved files without redoing completed work.
- **Steering applied:** `security.md` (human approval for cross-department plans, authorized verification before task completion and closure, mandatory tasks before closure, safety tasks never blocked, audit of approvals and overrides, private evidence with signed URLs, sanitized public map); `ai-intelligence.md` (hypotheses are not confirmed causes, LLM output never authorizes work; the planner uses deterministic templates and curated graph edges, no LLM); `tech.md` (React Leaflet and OpenStreetMap with attribution, no paid services, SLA computed on request because the free tier sleeps).
- **Backend:** `app/modules/tasks/` (models, `dag.py`, `planner.py`, `service.py`, `router.py`), `app/modules/public/`, migration `0009_repair_orchestration.py` (additive; downgrade refuses while plans or closed incidents exist). Incidents gained a `closed` status; closed incidents are excluded from active-incident queries, correlation joins and intelligence jobs through the existing `status = 'open'` filters.
- **Frontend:** Screens 22 (task queue), 23 and 25 (task detail with live camera and GPS evidence capture), 24 (repair plan with an `@xyflow/react` dependency graph), 26 (closure gates and public notice), 27 to 29 (public map and public incident detail). New dependencies: `leaflet@1.9.4` and `react-leaflet@4.2.1` (peer `react ^18`, checked with `npm view` before install), `@types/leaflet@1.9.15`. The map chunk is lazy-loaded.
- **Bug found by a test:** the concurrent approval test failed on the shared in-memory SQLite connection (one request's rollback discarded another's work). It now uses the existing file-based SQLite fixture with separate connections. A second finding: a duplicate approval raised an unhandled `IntegrityError`; approval now converts it to 409.

| Check (Phase 5) | Result |
|---|---|
| Backend `pytest --cov=app` (full suite) | 580 passed, 9 skipped (opt-in live DB, real embedding and live LLM tests), 0 failed; total coverage 86% |
| New backend tests | `test_repair_workflow.py` 4 (end-to-end demo incident, plan validation, concurrent approval and transition, public notice and merged hiding); `test_repair_properties.py` 3 (2 Hypothesis properties, 200 and 100 examples) |
| `app/modules/tasks/service.py` coverage | 41% as reported. The end-to-end test exercises approve, transitions, evidence and closure through HTTP; coverage likely under-counts async code paths without `concurrency = ["greenlet"]` (same effect noted in Phase 3) |
| Frontend | 75 Vitest tests in 11 files pass (6 new); type-check, lint (0 warnings) and build pass |
| Migration `0009` offline render (`alembic upgrade 0008:0009 --sql`) | Rendered without errors |
| Migration `0009` on Supabase | NOT RUN by the agent (live migrations are run by the user) |
| Live PostgreSQL test of task row locks | NOT RUN (no live test written for Phase 5) |
| Browser walk-through of the repair flow and public map | NOT RUN |

Limitations:
- An approved plan cannot be changed; a second approval returns 409. Re-planning after approval is deferred.
- A new complaint near a closed incident is not joined to it; staff must group it into a new incident.
- AI before/after image comparison, "I'm also affected" participation, notifications and stored SLA escalation records are not implemented.
- Public locations are rounded to 3 decimals (about 110 m); a single-report incident still shows an approximate area near the report.

## Phase 6: integration, acceptance testing and stabilization (Spec 12)

- **Spec:** `.kiro/specs/12-integration-acceptance/`. Executed directly in a regular Kiro agent chat, no sub-agents. The user applied migration `0009` and started the backend and frontend dev servers; the agent ran live tests, the scenario and browser checks against them.
- **Live database (read-only or rolled back):** revision `0009`; `verify_migration --live` 14/14 checks pass. Existing data intact: 21 complaints, 12 ingested documents, 6,323 embedded chunks. PostGIS distance and pgvector cosine queries return expected values. Live tests: `test_correlation_live.py` 5 passed, `test_knowledge_retrieval_live.py` 2 passed (after a test fix, below).
- **Synthetic end-to-end scenario** (`backend/scripts/e2e_synthetic_scenario.py`, real API in-process, live Supabase, private storage, Groq and Gemini, durable worker): 20/20 steps passed on the second run (`evaluation/results/e2e_synthetic_phase6.json`, incident `INC-2026-DH6PZECV`). The first run passed 19/20: reasoning failed with Groq HTTP 400, which led to the provider fix below. Synthetic staff and citizen accounts were deactivated after each run. Records are labelled `SYNTHETIC E2E` and the images are generated noise, not real repair evidence.
- **Live AI results:** Groq Whisper transcription, Gemini vision and Groq classification returned `ok` for all three complaints. Local MiniLM embeddings and correlation produced two candidates. Hybrid retrieval cited FHWA and NRIDA chunks with pages. The graph subgraph had 30 nodes and 42 edges. Groq reasoning (`openai/gpt-oss-20b`) returned 3 unverified hypotheses and 2 conditional risks; priority was 48.3 (moderate). `test_intelligence_live.py` passed (status complete, 3 hypotheses, 20 references, 0 removed). `evaluate_intelligence.py --mode live`: 2 complete, 1 insufficient evidence (unrelated report), 2 `provider_rate_limited` (Groq free-tier limit), citation validity 0.893.
- **Browser acceptance** (Playwright, Edge headless, external harness `civicstein-e2e/phase6.e2e.mjs`, short-lived synthetic accounts): 28/28 checks pass across public (desktop and 390 px mobile), citizen, roads official and admin screens, including map tiles and attribution, filters, public detail, intelligence tabs, repair plan graph, closure page, task queue and detail, user and department management, and role redirects. The only console errors are the expected 401 from the session check on first load. Screenshots are kept outside the repository.

Bugs found and fixed:
- **Groq HTTP 400 was terminal.** JSON-mode validation failures (`json_validate_failed`) are now retryable (`provider_invalid_json`); oversized or decommissioned-model errors map to clear codes. Only the provider's short machine `error.code` is read, never messages or echoed content. New tests in `test_provider_errors.py`.
- **Retrieval never abstained on unrelated queries** (0/5 in Phase 4). Added a usable-evidence gate (`KNOWLEDGE_EVIDENCE_*` settings); the before/after numbers are in `evaluation/README.md`.
- **Mobile header overflowed** (425 px page on a 390 px screen) after the Public map link was added; the link is now icon-only below `sm`.
- **Intelligence graph clipped its top rows** (default React Flow minimum zoom); the canvas is taller on large screens and fits the whole graph. The repair graph used light controls on the dark theme; it now uses dark mode.
- **Breadcrumbs showed raw route words** (`repair`, `intelligence`, `graph`); they now show readable labels and keep references monospaced.
- **The disabled "Intelligence" nav item** (a placeholder) was removed from the official console; intelligence is reached from each incident.
- **Test defects:** the live retrieval test assumed an empty corpus; the live Groq test read the unit-test settings with blank keys, so it always skipped; retrieval Property 7 hit a float-equality boundary at the new 0.5 threshold. All three tests were fixed; no production code was involved.
- **Coverage under-reporting:** `concurrency = ["greenlet", "thread"]` was added to the coverage config. Task service coverage is 91% (it was reported as 41% in Phase 5), total 92%. New `test_repair_security.py` (4 tests) covers assignment scope, upload validation, a cross-incident evidence reference (404), evidence exceptions, invalid cancellation not satisfying closure, and task-owner access to an incident outside its domains. No defects were found in those branches.

| Check (Phase 6) | Kind | Result |
|---|---|---|
| Backend `pytest --cov=app` | unit and integration (SQLite) | 592 passed, 9 skipped (opt-in live tests), 0 failed; 92% coverage |
| Live PostgreSQL tests (`CIVICSTEIN_LIVE_DB=1`) | live integration | 7 passed |
| Real MiniLM embedding test | live model (local) | 1 passed |
| Live Groq reasoning test | live provider | 1 passed |
| Synthetic end-to-end scenario | live integration | 20/20 steps |
| Retrieval evaluation | synthetic evaluation, live DB | see `evaluation/README.md` |
| Intelligence evaluation, live | synthetic evaluation, live provider | 2 complete, 1 abstained, 2 rate limited |
| Frontend Vitest | unit | 76 passed in 11 files |
| Type-check, ESLint, production build | static | pass, 0 warnings |
| Browser acceptance | end-to-end UI | 28/28 |

Limitations found in Phase 6:
- Gemini and Groq classified the synthetic water-leak report as roads and drainage, not water supply, so the incident had no water-supply tasks. AI classification remains advisory.
- `possible_duplicate_photo` was flagged on all three generated noise photos: the 64-bit difference hash of random noise collapses to similar values. Real photos were not tested.
- The evidence gate thresholds were chosen after looking at the existing evaluation queries; the improvement is optimistic.
- Groq's free tier rate-limited 2 of 5 reasoning calls in a burst; the job system retries with backoff.
- Not run: a dedicated live Tamil speech test; clicking approve, upload and verify through the browser (covered through the API scenario); live PostgreSQL row-lock tests for repair tasks; deployment.

### Final pre-deployment checkpoint

Done directly in a regular Kiro agent chat. Phases 4 to 6 had already been committed and pushed by the user as `d07a874`; this checkpoint's changes are uncommitted.

- **Why the water-leak report had no water-supply tasks:** the stored classification for the synthetic leak report was roads 0.8, drainage 0.7, water_supply 0.6. Gemini vision correctly described the generated photo as pure noise and returned no domains. The pipeline uses only the top category as each complaint's domain, so the incident's domains became roads and drainage, and the planner built templates for those. No bug in the planner or grouping; the gap was that a supervisor had no way to correct the departments.
- **Fix (existing architecture, no scenario hardcoding):** `POST /incidents/{ref}/repair-plans` accepts an optional `departments` list with a mandatory reason. Only a supervisor of an involved department or an administrator may use it. The proposal is rebuilt from the same templates, recorded in `basis.department_override` and the audit log, and still needs normal approval. The repair plan page has a "Correct departments" dialog. Water-related complaints are not automatically treated as pipe failures.
- **Provider failures in the UI:** `provider_failed` results now show a plain reason per error code (rate limit, malformed JSON, timeout, model unavailable and others) and say that automatic retries stopped. Retries are bounded by `JOB_MAX_ATTEMPTS` (3) with backoff of 30 s, 60 s and so on; the final attempt stores `provider_failed` while retrieval, graph paths and priority are kept.

| Check (pre-deployment) | Kind | Result |
|---|---|---|
| `test_repair_live.py` (committed synthetic rows, separate sessions, cleanup by id) | live PostgreSQL | 1 passed: 3 concurrent approvals gave 1 ok and 2 × 409; 3 concurrent acknowledges gave 1 ok and 2 × 409; 2 concurrent closures gave 1 ok and 1 × 409; cleanup removed every synthetic row |
| Browser interactions (`interactions.e2e.mjs`, fake camera and GPS, incident `INC-2026-3SSSZP7C`) | end-to-end UI | 4/4: propose and approve plan, inspection submit and verify, before and after photo upload, official cannot verify own work, supervisor verifies |
| Targeted backend regression (repair, retrieval, provider, intelligence, incidents, config) | unit and integration | 170 passed |
| Frontend Vitest, type-check, lint | unit and static | 77 passed; type-check and lint pass |
| Commit `d07a874` review | repository | 168 files; no environment files, credentials, logs, screenshots, media, restricted documents or secret patterns |

Remaining notes:
- `knowledge/graph/edges.json` quotes excerpts of up to 300 characters from sources marked non-redistributable. These are short attributed quotations, but they should be reviewed before a public release.
- The running dev backend must be restarted to pick up the department-correction endpoint and the Phase 6 retrieval and provider fixes.

## Phase 7: production deployment preparation (Spec 12, tasks 10 and 11)

Done directly in a regular Kiro agent chat. Latest commit before this work: `ff1473c`. Nothing below is committed, and **no public deployment has been made or tested yet**.

- **Licensing:** 33 of the 45 engineering graph edges cited sources marked `github_redistributable: false`. Their verbatim excerpts were replaced with independently worded summaries that keep the same source, chunk, page and conditions. The loader now rejects a quotation from a restricted source (`restricted_excerpt`). Verification checks the cited chunk, source and pages, and that the summary is not verbatim (45/45 pass). The graph UI labels these as "Source summary (paraphrased)". The three public-domain US federal sources keep verbatim excerpts. The graph version changed, so earlier intelligence results show as stale (`graph_version_changed`).
- **Public map filter:** the category filter matched only the primary department. It now matches any involved department, with a test.
- **Retrieval documentation:** the code comment, `docs/ENVIRONMENT.md` and Spec 12 claimed the Phase 6 evidence-gate thresholds were fixed before evaluation. They now say the thresholds were chosen after inspecting the existing evaluation queries.
- **Browser check of the supervisor department correction** (`civicstein-e2e/correction.e2e.mjs`, synthetic incident `INC-2026-LYXMTUV4`): passed. The default proposal had no water-supply steps, the dialog refused to submit without a reason, and version 2 added water-supply inspection and repair.
- **Render configuration** (`render.yaml`): native Python 3.11.9 runtime (so `knowledge/` at the repository root is available), build filters, a build-time model download (`scripts/prefetch_embedding_model.py`), `--workers 1`, proxy headers, health check, bounded pool, worker enabled, and all secrets as `sync: false` (adding `GROQ_API_KEY` and `GEMINI_API_KEY`). The static site gets a `Permissions-Policy` for camera, microphone and location. Referrer-Policy changed from `no-referrer` to `strict-origin-when-cross-origin`, so OpenStreetMap tile requests carry an origin as its tile policy asks.
- **Dockerfile:** now built from the repository root so `knowledge/sources.json` and `knowledge/graph/` are included, with the model baked in. Restricted documents are excluded by a root `.dockerignore`. Not built: Docker is not installed here.
- **Cold-start UX:** gateway, network and 503 errors now say the service may be starting up after a pause; storage and other server messages are unchanged. New `messages.test.ts`.
- **Guide:** new `docs/DEPLOYMENT.md` covers the dashboard steps, environment variables, deployment order, smoke tests, judge accounts, troubleshooting, rollback and free-tier behaviour.

| Check (Phase 7) | Result |
|---|---|
| Requirements install on Python 3.11.15 (temporary venv), `pip check` | no broken requirements |
| `scripts/check_production_config.py` on 3.11 | production settings valid, docs disabled; debug, http origin, `*` origin, weak secret and insecure cookie each rejected |
| `scripts/measure_runtime.py` on 3.11 (cold model cache) | app ready 8.3 s and 112 MB; graph 0.07 s and 114 MB; model download, load and first embed 36.6 s; peak 303 MB after one live hybrid search (6 hits). Measured on Windows, not on Render |
| `scripts/prefetch_embedding_model.py` | model cached in 29.6 s; tokenizer then found offline |
| Backend full suite | 594 passed, 10 skipped (opt-in live tests), 0 failed |
| Frontend | 80 Vitest tests in 12 files; type-check, lint and production build pass |
| Secret and tracked-file scan | no credentials, environment files, logs, media, screenshots or restricted documents tracked or pending; 5 pattern hits are test fixtures and placeholders |

Not done: the Render services, the real API URL in the static-site rewrite, the public smoke tests and memory measurement on Render all require the dashboard and are listed in `docs/DEPLOYMENT.md`.

## Final usability and release polish (Spec 12, task 12)
Done directly in a regular Kiro agent chat, without sub-agents. Starting point: commit `bd1b1c0` plus the still-uncommitted Phase 7 files. Nothing below is committed. No backend code, API contract, algorithm, database schema or dependency changed.
- **Citizen map, reproduced in the browser first:** the citizen "Map" tab was a disabled placeholder ("Available in a later release"), the home "Nearby issues" card was not a link, and the report location step (Screen 08) had no map at all. Leaflet itself worked: the public `/map` loaded OpenStreetMap tiles and markers. Fix: `/citizen/map` (and `/citizen/map/{ref}`) reuses the sanitized public map inside the citizen shell, with the same API and 3-decimal public coordinates. Screen 08 gained a lazily loaded map that shows only the reporter's own position, accuracy circle and pin; tapping it sets the problem location, which also gives a path when GPS permission is denied or unavailable. Leaflet maps are isolated stacking contexts so they never cover the fixed navigation.
- **Incident navigation:** Overview | Incident Analysis | Repair Plan | Closure tabs on the four incident pages. New full-width `/incidents/{ref}/analysis` page (official and admin consoles) with eight sections, built only from the existing incident and intelligence endpoints. The Overview keeps a compact summary with a "View Incident Analysis" button; merge, split, proposal review and the earlier `intelligence/{tab}` views are retained.
- **Plain language:** UI labels follow the agreed terminology table (for example "Reports are close together", "Strength of connection", "Possible underlying cause", "Problems that could happen next", "Supporting engineering references", "Must be completed first", "More investigation needed", "Department"). Numeric scores, weights, edge types and identifiers moved into collapsed "Technical details" sections. The public map filter is labelled "Department", and each card lists the other departments involved, so a match on a secondary department is visible. Signal words such as "Strong" or "Moderate" use display thresholds (0.67 and 0.34) chosen for wording only; they are not calibrated.
- **Graph:** columns read reports → symptoms → possible causes → consequences and infrastructure → future risks, departments and actions; columns are vertically centred with one deterministic crossing-reduction pass (Property 18 still holds). Edges carry plain labels ("may cause", "may indicate", "may affect", "requires inspection", "handled by", "could lead to"); node colours separate observed, suspected (dashed, unverified) and conditional future items; edges can be selected; a "How to read this graph" box sits beside the selection details.
- **Repair workflow wording:** every plan step and task states the responsible department, what must be completed first, the evidence required and who verifies (a supervisor of the owning department who did not submit the work, or an administrator). Task pages gained an "At a glance" block. All server-side constraints are unchanged.
- **Stale and provider states:** the generated time is shown; the stale notice explains why the result may be out of date, who can request an update and what happens meanwhile; a running update over an existing version is announced while that version stays visible.
- **One reanalysis:** the running backend reported `graph_version_changed` for synthetic demo incident `INC-2026-5V6EKXAV`, so a short-lived synthetic water-supply supervisor requested one reanalysis through `POST /incidents/{ref}/intelligence/generate` with a recorded reason, then was deactivated. Result: version 2, complete, graph `1:e4ab6209267fd194`, model `openai/gpt-oss-20b`, 2 possible causes, 5 references, 2 candidate risks, priority high; no longer stale. No other incident was reanalyzed. Closed incidents `INC-2026-DH6PZECV` and `INC-2026-PHCZL6J9` remain stale because only open incidents can be reanalyzed.

| Check (release polish) | Result |
|---|---|
| Citizen map browser suite (`civicstein-e2e/citizen_map.e2e.mjs`; mobile and desktop; GPS granted, denied and unavailable) | 48 passed |
| Analysis, graph, repair, roles, department correction dialog, public department filter, light and dark, mobile (`polish.e2e.mjs`) | 83 passed |
| Loading, pending-update and provider-failure states (`polish_states.e2e.mjs`, intercepted responses in the browser only) | 3 passed |
| Frontend Vitest | 84 passed in 13 files (new `IncidentAnalysisPage.test.tsx`) |
| Type-check, lint, production build | pass |
| Backend tests | not re-run: no backend code changed |