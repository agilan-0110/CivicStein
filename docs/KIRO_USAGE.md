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