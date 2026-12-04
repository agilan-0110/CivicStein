# Design Document: Integration, Acceptance Testing and Deployment Readiness

## Approach

- **Live database:** reuse the opt-in live tests (`CIVICSTEIN_LIVE_DB=1`): `test_correlation_live.py`, `test_knowledge_retrieval_live.py` and `scripts/verify_migration.py --live --revision 0009` (no-op upgrade at head). They use rolled-back transactions or delete only their own rows by id.
- **Live AI:** reuse `test_intelligence_live.py` (`CIVICSTEIN_LIVE_LLM=1`) and the synthetic end-to-end scenario, which runs the real speech, vision, classification, embedding, correlation and reasoning steps.
- **End-to-end scenario:** `backend/scripts/e2e_synthetic_scenario.py` drives the FastAPI app in-process (`httpx.ASGITransport`) against the configured database and evidence storage, and runs the durable worker loop (`run_once`) between steps. It creates short-lived synthetic staff accounts with random in-memory passwords that are never printed, and deactivates them at the end. Every record is labelled `SYNTHETIC E2E`.
- **Retrieval gating:** a candidate is usable only if (a) its vector similarity meets a stricter usable threshold, or (b) at least two distinctive (non-stopword, non-generic) query terms match. Results that fail the gate are dropped, so an unrelated query can return `insufficient_evidence`. The thresholds (0.5, 3 terms, 50% coverage) were chosen after inspecting the existing evaluation queries' similarities and matched-term counts, so the before/after comparison on that dataset is optimistic, not an independent test.
- **Browser checks:** Playwright scripts in the external e2e harness against the user-started servers; screenshots kept outside the repository.
