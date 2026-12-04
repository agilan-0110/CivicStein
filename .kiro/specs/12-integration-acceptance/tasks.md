# Implementation Plan: Integration, Acceptance Testing and Deployment Readiness

## Tasks

- [x] 1. Checkpoint state, remove stray generated file
  - _Requirements: 5.2_
- [x] 2. Live database validation
  - _Requirements: 1.1, 1.2_
- [x] 3. Live AI validation
  - _Requirements: 2.1, 2.2_
- [x] 4. Retrieval relevance gating with before/after evaluation
  - _Requirements: 4.1, 4.2_
  - Note: thresholds were selected using the existing evaluation queries; Requirement 4.2's "without tuning to that dataset" is not fully met, and the comparison is optimistic.
- [x] 5. Task service branch review and security tests
  - _Requirements: 5.1_
- [x] 6. Synthetic end-to-end scenario on the live stack
  - _Requirements: 3.1, 3.2_
- [x] 7. Browser acceptance checks
  - _Requirements: 6.1_
- [x] 8. Final regression and documentation
  - _Requirements: 6.2_

## Notes

- Live speech, Tamil normalization and evidence-consistency checks ran only inside the end-to-end scenario (English text with one voice clip); no dedicated Tamil live provider test was run.
- Browser checks ran against the user's running dev servers with short-lived synthetic accounts.
- [x] 9. Pre-deployment checkpoint: classification investigation, supervisor department correction, live PostgreSQL repair races, browser repair interactions, provider-failure UI states, commit review
  - _Requirements: 3.1, 5.1, 6.1_
- [x] 10. Release readiness: restricted graph excerpts replaced by summaries, public category filter across all involved departments, retrieval documentation corrected, correction control verified in the browser, Render configuration, model prefetch, production config validation, `docs/DEPLOYMENT.md`
  - _Requirements: 5.1, 5.2, 6.2_
- [ ] 11. Public deployment smoke tests on the real Render URLs (manual dashboard steps pending; see `docs/DEPLOYMENT.md`)
  - _Requirements: 6.1_
- [x] 12. Final usability and release polish: citizen map and location pin, incident tabs and full-width Incident Analysis page, plain-language labels with Technical details, graph readability, repair workflow wording, stale and provider explanations, one synthetic reanalysis, browser verification
  - _Requirements: 6.1, 6.2_