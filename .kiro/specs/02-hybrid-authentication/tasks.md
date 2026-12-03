# Implementation Plan: Hybrid Authentication

## Overview

Implementation is Python (FastAPI, SQLAlchemy 2 async, Alembic) for the backend and TypeScript (React, Vite, Tailwind v3, shadcn/ui) for the frontend, as stated in the design. Work proceeds backend first (dependencies, config, models and migrations `0002`/`0003`, primitives, repositories, services, routers, security wiring, scripts, tests), then the frontend (foundation, theme, shared UI, auth state, screens, layouts, tests), then infrastructure files, documentation and final verification.

Rules for every task:
- Do not add complaint, evidence, incident, task or AI tables or endpoints.
- Do not log or return passwords, hashes, tokens or activation links.
- Add no paid service, email provider, Redis or queue.
- Report test results only after running them. Record skipped tests with reasons.
- Do not start long-running dev servers from a task. Run `pytest` and `vitest` in single-run mode.
- Lime accent is `#C5F36B` (user-specified). Do not substitute another value.

## Tasks

- [x] 1. Backend dependencies, configuration and error codes
  - [x] 1.1 Add pinned dependencies to `backend/requirements.txt`
    - Add `PyJWT==2.10.1` (runtime) and `hypothesis==6.122.3` (test).
    - Confirm both resolve alongside the existing pins.
    - _Requirements: 24.1, 24.2_

  - [x] 1.2 Extend `backend/app/core/config.py` and `backend/.env.example` with auth settings
    - Add settings: access token TTL (default 15 min), refresh token TTL (7 days), absolute session lifetime (30 days), activation token TTL (48 h), JWT algorithm (fixed `HS256`), cookie `Secure` and `SameSite`, login throttle limits (5 per email+IP, 20 per IP) and window (15 min), registration limit (10 per hour per IP), throttle HMAC key reuse of `SECRET_KEY`, Argon2 time and memory cost, bootstrap admin variable names.
    - Add startup validation: outside `development`, `Secure` must be true and `SECRET_KEY` must be at least 32 characters, else raise `ConfigurationError`. `SameSite=None` requires `Secure`.
    - Add placeholder-only entries with comments to `.env.example`. Do not touch the real `.env`.
    - _Requirements: 4.4, 6.4, 7.7, 8.3, 14.2, 14.3, 14.4, 15.4, 15.6, 24.3_

  - [x] 1.3 Add auth error classes to `backend/app/core/exceptions.py`
    - Add `INVALID_CREDENTIALS` (401), `REGISTRATION_FAILED` (422), `PASSWORD_POLICY_VIOLATION` (422, detail is a list of rule codes), `ACTIVATION_INVALID` (400), `TOO_MANY_REQUESTS` (429 with `Retry-After`), `SESSION_INVALID` (401), `CSRF_FAILED` (403), `ORIGIN_NOT_ALLOWED` (403).
    - Make the handler emit `Retry-After` and the standard envelope. Never include token values or stack traces.
    - _Requirements: 3.3, 4.6, 6.2, 7.2, 9.5, 14.5, 14.6, 15.5, 16.2_

  - [ ]* 1.4 Write unit tests for config validation and new errors
    - Test insecure cookie settings outside development fail startup, short secret fails, development allows `Secure=false`.
    - Test each new error serializes to the envelope and 429 carries `Retry-After`.
    - _Requirements: 14.4, 15.4, 16.2_
    - **Not done:** cookie-policy validation is covered indirectly (production app test); dedicated tests are still open.

- [x] 2. Data models and Alembic migrations 0002 and 0003
  - [x] 2.1 Create ORM models for departments, users and audit logs
    - `modules/departments/models.py`, `modules/users/models.py` (role and language enums, normalized unique email, nullable `password_hash`, CHECK that department is set exactly for `official` and `supervisor`), `modules/audit/models.py` (nullable actor, JSONB detail, no update or delete helpers).
    - UUID keys and UTC timestamps.
    - _Requirements: 1.3, 1.4, 1.8, 13.2, 13.5_

  - [x] 2.2 Create ORM models for sessions, activation tokens and throttle counters
    - `modules/auth/models.py`: `Session` (token family, current token hash unique, CSRF hash, rotation counter, refresh and absolute expiry, `revoked_at`), `ActivationToken` (hash unique, expiry, `used_at`), `LoginThrottleCounter` (composite PK of scope, key hash, window start).
    - _Requirements: 1.1, 7.1, 8.2, 8.3_

  - [x] 2.3 Write migration `0002` (departments, users) and register models in `migrations/env.py`
    - `down_revision = "0001"`. Seed the five departments with fixed UUIDs using insert with `ON CONFLICT DO NOTHING`.
    - Downgrade removes only objects it created, including enum types.
    - Import all new models in `migrations/env.py` so metadata is complete.
    - _Requirements: 1.1, 1.2, 1.5, 1.6, 1.7_

  - [x] 2.4 Write migration `0003` (sessions, activation_tokens, login_throttle_counters, audit_logs)
    - `down_revision = "0002"`. Add indexes on `token_family_id` and unique indexes on token hashes. No complaint, evidence, incident, task or AI tables.
    - Working downgrade that removes only its own objects.
    - _Requirements: 1.1, 1.2, 1.7, 7.1, 24.4_

  - [ ]* 2.5 Write migration tests against the disposable `TEST_DATABASE_URL`
    - Test upgrade to head, five departments exactly once, re-running the seed leaves five rows with unchanged IDs, expected unique indexes exist, and downgrade to `0001` removes only the new objects.
    - Skip with a recorded reason when `TEST_DATABASE_URL` is not set.
    - _Requirements: 1.5, 1.6, 1.7, 22.6_
    - **Not done:** no disposable Postgres test database exists. Replaced for now by the user's non-destructive live verification (19.3) and isolated SQLite tests.

- [x] 3. Security primitives: guest tokens, JWT, password policy, log redaction
  - [x] 3.1 Implement `modules/auth/tokens.py` guest credential utilities
    - `generate_guest_credential`, `hash_guest_credential`, `bind_credential_to_resource`, `verify_guest_credential` (uses `hmac.compare_digest`), `extract_guest_credential_from_header` (Authorization header only).
    - Confirm `core/security.generate_secure_token` rejects fewer than 32 bytes. Never log tokens. Expose no complaint endpoint.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8_

  - [x]* 3.2 Write property test for token entropy
    - **Property 1: Token generation enforces minimum entropy**
    - **Validates: Requirements 2.1, 2.2**

  - [x]* 3.3 Write property test for hash determinism and format
    - **Property 2: Hash determinism and format**
    - **Validates: Requirements 2.3**

  - [x]* 3.4 Write property test for guest credential resource binding
    - **Property 3: Guest credential resource binding**
    - **Validates: Requirements 2.7**

  - [x] 3.5 Implement `modules/auth/jwt.py`
    - `encode_access_token` and `decode_access_token` with PyJWT, `HS256` only, `algorithms=["HS256"]` on decode so `alg=none` fails. Claims: `sub`, `role`, `dept`, `sid`, `iat`, `exp`, `jti`. No email, password or hash.
    - Map every decode failure to `UnauthorizedError` with the standard envelope.
    - _Requirements: 6.4, 6.5, 6.6, 6.7_

  - [x]* 3.6 Write property test for access token round trip and claim invariants
    - **Property 5: Access token round trip and claim invariants**
    - **Validates: Requirements 6.5, 6.6**

  - [x] 3.7 Implement `modules/auth/password_policy.py` and `common_passwords.txt`
    - `validate_password(password, *, email, display_name) -> list[str]` returning `too_short`, `too_long`, `matches_identity`, `common_password`.
    - Bundle at least 1,000 common passwords, loaded once into a `frozenset`. Accept any Unicode with no character-class rules.
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_

  - [x]* 3.8 Write property test for password policy predicate
    - **Property 7: Password policy predicate correctness**
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.4**

  - [x] 3.9 Extend log redaction in `backend/app/core/logging.py`
    - Recursively redact keys `password`, `new_password`, `current_password`, `token`, `access_token`, `refresh_token`, `csrf_token`, `activation_token`, `authorization`, `cookie` at any depth in dicts and lists, and redact `Set-Cookie` values. Leave other keys unchanged.
    - _Requirements: 15.1, 15.2_

  - [x]* 3.10 Write property test for recursive selective redaction
    - **Property 12: Log redaction is recursive and selective**
    - **Validates: Requirements 15.1, 15.2**

- [x] 4. Audit and departments modules
  - [x] 4.1 Implement the `audit` module (`repository.py`, `service.py`, `schemas.py`)
    - `record(actor_id | None, action_code, target_id, request_id, detail)` runs inside the caller's transaction and opens none of its own. A failed write propagates so the caller rolls back.
    - Strip secret keys (`password`, `password_hash`, `token`, `activation_token`, `activation_link`) from `detail` at any depth. Provide no update or delete operation.
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6_

  - [x]* 4.2 Write property test for audit detail sanitization
    - **Property 11: Audit detail never contains secret fields**
    - **Validates: Requirements 13.3**

  - [x] 4.3 Implement the `departments` module (`schemas.py`, `repository.py`, `service.py`)
    - List departments (ID and name), and list with per-department user counts for admins. No create, rename or delete operation.
    - _Requirements: 12.7, 12.8_

- [x] 5. Repositories
  - [x] 5.1 Implement `modules/users/repository.py`
    - Get by ID and normalized email, create, update fields, filtered and paginated search (role, department, active state, email or display name; default 20, max 100), count active admins. Parameterized SQLAlchemy only.
    - _Requirements: 1.8, 12.1, 16.7_

  - [x] 5.2 Implement `modules/auth/repository.py`
    - Sessions: create, get by token hash, atomic rotate via conditional `UPDATE ... WHERE current_token_hash = :old RETURNING id`, revoke one, revoke family, revoke all for user except one.
    - Activation tokens: create, claim unused unexpired token atomically, invalidate prior tokens for a user.
    - Throttle: atomic upsert increment returning count, reset email+IP row, opportunistic prune of old windows.
    - _Requirements: 4.3, 4.7, 7.1, 7.5, 8.2, 8.6, 16.7_

- [x] 6. Services
  - [x] 6.1 Implement the login and registration throttle in `modules/auth/throttle.py`
    - Fixed-window counters keyed by keyed hash of normalized email plus IP, and by IP. Unknown and known emails use the same counters. Return `Retry-After` seconds when the limit is reached. Registration limit of 10 per hour per IP.
    - _Requirements: 3.7, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

  - [x] 6.2 Implement `AuthService` registration, login and activation in `modules/auth/service.py`
    - `register`: citizen only, ignore role fields, same error shape for duplicate email, no session created, password policy applied.
    - `login`: generic `INVALID_CREDENTIALS` for unknown, wrong password, inactive and no-hash, dummy Argon2 verification for unknown email, create session, issue access token, CSRF token and refresh token (hash stored), Argon2 rehash when parameters are outdated, redacted outcome log line.
    - `activate`: atomic set password, activate user, mark token used; one generic `ACTIVATION_INVALID` error.
    - `create_admin_directly` for the bootstrap script only. One explicit transaction per mutating operation.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.5, 4.6, 5.7, 6.1, 6.2, 6.3, 6.9, 15.3, 16.6, 24.4_

  - [x] 6.3 Add refresh rotation, logout and change-password to `AuthService`
    - `refresh`: validate CSRF hash, rotate with the atomic conditional update, detect reuse and revoke the whole token family, reject unknown, expired, revoked or inactive-user cases with `SESSION_INVALID`.
    - `logout`: revoke the session if the cookie is valid, otherwise do nothing; always succeed.
    - `change_password`: verify current password (wrong value counts in the throttle), reject new equal to current, update hash, revoke all other sessions.
    - _Requirements: 8.1, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 9.6, 9.7, 9.8_

  - [x] 6.4 Implement `modules/users/service.py`
    - Self profile update (display name and preferred language only).
    - Admin: create privileged user with null hash and activation token (hash stored, link returned once, printed to console in `development`), list, get, patch role or department (apply the role-versus-department rule, revoke sessions, audit), deactivate (revoke sessions, block self and last active admin with 409), reactivate (only with password hash), reissue activation (invalidate earlier tokens).
    - Every privileged action writes an audit row in the same transaction. No audit rows for logins or profile edits.
    - _Requirements: 1.4, 4.2, 4.3, 4.4, 4.7, 4.8, 4.9, 8.9, 10.2, 10.3, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 13.1, 13.6_

  - [x]* 6.5 Write property test for registration never granting a non-citizen role
    - **Property 4: Registration never grants a non-citizen role**
    - **Validates: Requirements 3.2, 21.3**

  - [x]* 6.6 Write property test for refresh rotation and reuse detection
    - Use a fake in-memory repository with the same interface. Include simultaneous same-token presentations in generated sequences.
    - **Property 6: Refresh rotation is single-use and reuse revokes the family**
    - **Validates: Requirements 8.1, 8.4, 8.6**

  - [x]* 6.7 Write property test for new password differing from current
    - **Property 8: New password cannot equal current password**
    - **Validates: Requirements 9.8**

  - [x]* 6.8 Write property test for profile self-update rejecting disallowed fields
    - **Property 10: Profile self-update rejects disallowed fields and changes nothing**
    - **Validates: Requirements 10.3**

  - [x]* 6.9 Write property test for login throttle threshold and reset
    - **Property 13: Login throttle trips exactly at threshold and resets on success**
    - **Validates: Requirements 7.2, 7.3, 7.4, 7.5**

- [x] 7. Checkpoint - Services and primitives
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Authorization, routers, CSRF and cookies
  - [x] 8.1 Implement `modules/auth/dependencies.py`
    - `get_current_user` (decode bearer access token, reload user from DB, check session not revoked and user active), `require_roles(*roles)` (403), `require_department_scope(getter)` (404 for another department, admin bypass), and the declarative `AUTHORIZATION_MATRIX` table that tests can enumerate.
    - Role and department come from the DB row, never the token.
    - _Requirements: 6.7, 6.8, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8_

  - [x] 8.2 Implement cookie, CSRF, Origin and cache-header helpers in `modules/auth/http_security.py`
    - Set and clear the Refresh_Cookie (HttpOnly, `Path=/api/v1/auth`, `Max-Age`, `Secure` and `SameSite` from settings).
    - Constant-time CSRF check of `X-CSRF-Token` against the session hash, Origin allow-list check for `/auth/refresh` and `/auth/logout`, and a `Cache-Control: no-store` response hook for `/api/v1/auth`, `/api/v1/users`, `/api/v1/admin`.
    - _Requirements: 14.1, 14.2, 14.3, 14.5, 14.6, 14.8_

  - [x] 8.3 Implement auth `schemas.py` and `router.py`
    - Routes: `POST /auth/register` (201), `/auth/login`, `/auth/refresh`, `/auth/logout` (204), `/auth/activate`, `/auth/change-password`, `GET /auth/me`.
    - Pydantic v2 models with `extra="forbid"`, password and token fields as `SecretStr` or write-only, no refresh token in any JSON body, throttle and `Retry-After` handling. Routers only validate and authorize.
    - _Requirements: 3.1, 3.2, 3.5, 3.7, 6.1, 8.10, 10.1, 10.4, 10.5, 16.1, 16.3, 16.5_

  - [x] 8.4 Implement users and admin `schemas.py` and routers
    - `PATCH /users/me`; `GET|POST /admin/users`; `GET|PATCH /admin/users/{id}`; `POST /admin/users/{id}/deactivate|reactivate|reissue-activation`; `GET /admin/departments`.
    - Register static routes before dynamic `{id}` routes. Admin-only routes use `require_roles("admin")` and return 403 for others. Departments endpoint is open to any authenticated role and adds counts only for admin. Responses never include hashes.
    - _Requirements: 4.1, 4.10, 10.2, 10.3, 10.5, 12.1, 12.7, 12.9, 16.1, 16.4, 16.5_

  - [x] 8.5 Wire routers, CORS and headers into `backend/app/main.py`
    - Include the auth, users, admin and departments routers under `/api/v1`. Keep CORS restricted to configured origins with credentials, never `*`. Add the no-store hook and expose `Retry-After` and `X-Request-ID` as needed.
    - _Requirements: 14.7, 14.8, 16.1, 16.2, 16.3_

  - [x]* 8.6 Write property test for the authorization matrix
    - Enumerate every (role, route group, department relation) combination from `AUTHORIZATION_MATRIX`.
    - **Property 9: Authorization matrix is enforced for every role/route-group/department combination**
    - **Validates: Requirements 11.2, 11.3, 11.4, 11.5, 11.7, 11.8**

  - [x]* 8.7 Write HTTP integration tests for the auth surface
    - Cover registration and duplicate email, valid and invalid login, expired, malformed and `alg=none` tokens, refresh rotation, reuse detection, concurrent refresh, logout, revoked sessions, disabled accounts, activation expiry and single use, public official-registration rejection, CSRF and Origin rejection, throttling with `Retry-After`, change password, `no-store` headers, and cookie attributes.
    - Add IDOR tests for `/admin/users/{id}` and role-escalation tests for registration and profile payloads.
    - _Requirements: 3.1, 3.3, 4.5, 4.6, 4.10, 6.2, 6.7, 6.8, 7.2, 8.4, 8.5, 8.6, 8.7, 9.6, 10.3, 11.3, 14.1, 14.5, 14.6, 14.8, 21.1, 21.4, 21.5_

  - [x]* 8.8 Write tests for audit rollback, admin rules and credential redaction in logs
    - Test audit row creation per privileged action, rollback of the action when the audit write fails, self and last-admin deactivation returning 409, department-rule enforcement, and absence of secrets in captured log output.
    - _Requirements: 12.2, 12.4, 12.6, 13.1, 13.4, 13.6, 15.1, 21.1_

- [x] 9. Scripts
  - [x] 9.1 Implement `backend/scripts/bootstrap_admin.py` and document it
    - Read email and password from environment variables or prompt with hidden input. Apply the password policy. If the admin exists, change nothing and print that nothing was changed. Write an audit row with actor `system`. Print the activation link only in `development` when relevant. Never print the password or hash. No hardcoded credentials.
    - Add usage with placeholder values to `README.md` and the bootstrap variables to `.env.example` if missing.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8_

  - [x] 9.2 Implement `backend/scripts/verify_migration.py`
    - Opt-in only (`--live` or `CIVICSTEIN_VERIFY_LIVE=1`), otherwise exit without action. Exit with a clear message when the database URL is missing. Run `alembic upgrade head` only, then check five departments exactly once, expected tables and unique indexes, and revision equals head. Never downgrade, drop or truncate.
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5_

  - [x]* 9.3 Write tests for the scripts
    - Test the bootstrap CLI against the disposable test database (create, idempotent rerun, policy rejection, no secret in output) and that `verify_migration.py` exits without action when not opted in or when the URL is missing.
    - _Requirements: 5.4, 5.5, 5.6, 22.4, 22.5_

- [x] 10. Checkpoint - Backend complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Frontend Part A: foundation
  - [x] 11.1 Scaffold the Vite React TypeScript app in `frontend/`
    - Create the Vite `react-ts` project, keeping the existing `components` and `public/icons` placeholders. Add React Router. Create the feature folders from the design (`components`, `features/{auth,citizen,department,complaints,incidents,maps,notifications}`, `hooks`, `layouts`, `services`, `types`, `utils`).
    - _Requirements: 17.1_

  - [x] 11.2 Configure TypeScript strict, Tailwind CSS v3, shadcn/ui and ESLint
    - `tsconfig` with `strict`, `noUnusedLocals`, `noUnusedParameters` and the `@/*` alias. Install Tailwind v3 (not v4) with PostCSS and autoprefixer. Run shadcn init with CSS variables. Configure ESLint with typescript-eslint and react-hooks rules. Add scripts `type-check` (`tsc --noEmit`), `lint`, `test` (`vitest --run`), `build`.
    - Install Vitest and React Testing Library with jsdom.
    - _Requirements: 17.1, 23.1, 23.2, 23.3_

  - [x] 11.3 Configure `vite.config.ts`, PWA and environment
    - Dev proxy `/api` to `http://localhost:8000`. Add `vite-plugin-pwa` with a Workbox runtime rule `NetworkOnly` for `/^\/api\//`, API paths excluded from precache and navigation fallback. Create the PWA manifest and icon placeholders.
    - Add `frontend/.env.example` with a `VITE_API_BASE_URL` placeholder and `src/config.ts` reading it. No secrets.
    - _Requirements: 14.12, 17.1, 17.3_

  - [x] 11.4 Implement types, in-memory token store and typed API client
    - `types/` for `User`, `Department`, `AuthState`, `ApiError`. `services/tokenStore.ts` keeps access token and CSRF token in module memory only. `services/apiClient.ts` attaches the bearer token, sends credentials only to the API origin, parses the `{"error":{...}}` envelope, exposes `Retry-After`, and on a 401 performs one refresh then one retry, otherwise clears state and signals logout.
    - Never write tokens to `localStorage`, `sessionStorage`, IndexedDB or Cache Storage.
    - _Requirements: 14.9, 14.11, 17.4_

  - [x]* 11.5 Write unit tests for the token store, API client and storage guard
    - Test token store isolation, single refresh and single retry on 401, failure path clearing state, `Retry-After` parsing, and that `Storage.prototype.setItem` is never called with token values during a login and refresh flow.
    - _Requirements: 14.9, 14.11, 23.4, 23.5_

- [x] 12. Theme, shared components and layouts
  - [x] 12.1 Define Graphite & Lime design tokens and fonts
    - In `tailwind.config.ts` and CSS variables define: graphite `#171A1F`, lime `#C5F36B`, border `#30363F`, elevated surface `#22272E`, light text/surface `#F4F5F7` and `#FFFFFF`, success `#16A34A`, info `#2563EB`, warning `#D97706`, danger `#DC2626`. Provide dark and light variants and a card radius token.
    - Self-host Space Grotesk (headings), Inter (body) and Noto Sans Tamil via `@fontsource`. Verify text contrast meets WCAG 2.1 AA in both themes and note any pair that fails.
    - _Requirements: 17.2, 17.5_

  - [x] 12.2 Implement the theme provider
    - `ThemeProvider` and `useTheme` supporting `light`, `dark` and `system`, applying a class on the root element. Theme preference may use `localStorage`, but no auth value ever may.
    - _Requirements: 17.2, 17.5_

  - [x] 12.3 Build shared UI components and layout shells
    - Add needed shadcn components (button, input, label, checkbox, select, dialog, table, card, toast). Implement `BrandMark` (geometric network-node SVG, no "CS" monogram), `EmptyState`, `SafetyNotice`, `LoadingScreen`, `SimulatedNoticeBanner`, `PasswordPolicyHint`, and `PublicLayout` (header, footer, simulated-workflow notice, theme toggle).
    - Visible keyboard focus, labelled controls, usable at 360 px and 1280 px without horizontal page scrolling.
    - _Requirements: 17.5, 17.6, 17.7, 17.8, 19.3, 19.5_

- [x] 13. Auth state and route protection
  - [x] 13.1 Implement auth services and `AuthContext`
    - `services/authService.ts` and `adminService.ts` wrappers, `AuthContext` with `useAuth` (`loading`, `authenticated`, `anonymous`). On load call `POST /auth/refresh` once before rendering protected routes. Provide login, register, activate, logout, change-password and profile update actions. Add retry-after and rule-code message mapping in `utils/`.
    - _Requirements: 14.10, 14.11, 18.7, 18.8, 19.6, 19.7_

  - [x] 13.2 Implement route guard logic and `RequireRole`
    - Pure function `decideRoute(authState, requiredRoles)` returning `loading`, `redirectToLogin`, `notAuthorized` or `allow`. `returnTo` accepted only as a same-origin relative path starting with a single `/`. Show `LoadingScreen` while refresh is pending so no protected content flashes. Add the post-login redirect map (citizen to `/citizen`, official and supervisor to `/official`, admin to `/admin`).
    - _Requirements: 18.10, 20.6, 20.7, 20.8_

  - [x]* 13.3 Write unit tests for guard decisions and `returnTo` validation
    - Test every role against each guarded route, loading state, open-redirect inputs (`//evil.example`, `https://evil.example`, `\\evil`), and role-based post-login redirect.
    - _Requirements: 18.10, 20.6, 20.8, 23.4_

- [x] 14. Frontend screens: public, auth and citizen
  - [x] 14.1 Implement Landing at `/` (Screens 01 and 02)
    - Responsive hero, five infrastructure domains, no statistics, calls to action for Login and Registration, and a guest-report entry labelled as coming in a later release.
    - _Requirements: 18.1, 18.2, 17.7, 17.8_

  - [x] 14.2 Implement Login at `/login` (Screen 03)
    - Email and password with inline validation and loading state, generic failure message, 429 retry message using `Retry-After`, a single "continue without account" section for guest report and tracking, no mention of a 12-character token, placeholder `official@example.org`, no city, zone or `.gov` text. Redirect by role on success.
    - _Requirements: 18.3, 18.4, 18.5, 18.8, 18.10_

  - [x] 14.3 Implement Citizen Registration at `/register` (Screen 04)
    - Display name, email, password with policy hint, consent checkbox and language preference (`en`/`ta`), placeholder `citizen@example.com`. Show rule-code messages next to the field on 422 and a retry message on 429. Route to Login on success.
    - _Requirements: 18.5, 18.6, 18.7, 18.8_

  - [x] 14.4 Implement Activation at `/activate`
    - Read the token from the URL fragment only, show the set-password form, call `POST /auth/activate`, remove the fragment from the address bar immediately, show a generic error on failure, and route to Login on success.
    - _Requirements: 18.9_

  - [x] 14.5 Implement Citizen Home at `/citizen` (Screen 05)
    - Signed-in display name, five categories with untruncated subtitles, disabled "Report an issue" labelled as available later, honest "My reports" empty state, and the hazard safety notice (keep away, contact emergency or utility services).
    - _Requirements: 19.1, 19.2, 19.3, 17.8_

  - [x] 14.6 Implement Citizen Profile at `/citizen/profile` (Screen 13)
    - Show email and role, edit display name and language, change-password dialog (keeps the session and shows confirmation on success), and log out calling `POST /auth/logout`, clearing memory and routing to Login. Use the network-node `BrandMark`.
    - _Requirements: 19.4, 19.5, 19.6, 19.7_

- [x] 15. Official and administration layouts
  - [x] 15.1 Implement the Official layout and `/official` overview (Screen 14)
    - Sidebar, breadcrumb and user footer; active item and breadcrumb derived from the route; only existing features listed, later ones labelled upcoming; honest empty overview showing the user's own department name.
    - _Requirements: 20.1, 20.2, 17.8_

  - [x] 15.2 Implement the Administration layout and `/admin` overview (Screens 30 to 32)
    - Sidebar and breadcrumb; overview shows real counts from the API only, else an empty state.
    - _Requirements: 20.3, 17.8_

  - [x] 15.3 Implement `/admin/users`
    - Table with responsive horizontal overflow, role, department and active filters, search, pagination, create-official dialog showing the activation link once with a copy action, and confirmed deactivate, reactivate and reissue actions. Handle 409 and 403 messages.
    - _Requirements: 20.4, 12.1, 12.4_

  - [x] 15.4 Implement `/admin/departments`
    - Read-only list of the five departments with user counts, and no control to register a domain.
    - _Requirements: 20.5, 12.7, 12.8_

- [x] 16. Routing and frontend tests
  - [x] 16.1 Wire routes in `App.tsx` and `main.tsx`
    - Routes `/`, `/login`, `/register`, `/activate`, `/citizen`, `/citizen/profile`, `/official`, `/admin`, `/admin/users`, `/admin/departments`, and a not-found or not-authorized fallback, using `RequireRole`, `AuthProvider` and `ThemeProvider`.
    - _Requirements: 18.10, 20.6, 20.7, 20.8_

  - [ ]* 16.2 Write component tests for key screens
    - Test Login (generic error, 429 message, role redirect), Registration (rule-code messages), Activation (fragment removed from the URL), Profile (logout clears state), Admin users (activation link shown once), and absence of fabricated data in empty states.
    - _Requirements: 17.8, 18.3, 18.7, 18.8, 18.9, 19.7, 20.4_
    - **Partly done:** only the activation fragment test exists (`ActivatePage.test.ts`); other screen component tests are open.

- [x] 17. Checkpoint - Frontend complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 18. Infrastructure and documentation
  - [x] 18.1 Create `backend/Dockerfile`
    - Base `python:3.11.9-slim`, non-root user, install `requirements.txt`, command using `${PORT:-8000}`. No secrets in the image.
    - _Requirements: 24.1, 24.3_

  - [x] 18.2 Create `render.yaml` with placeholders
    - Backend web service and static frontend with `sync: false` placeholders for secrets (`DATABASE_URL`, `SECRET_KEY`, allowed origins, cookie settings). No real credentials.
    - _Requirements: 14.2, 15.6, 24.1_

  - [x] 18.3 Create `.github/workflows/ci.yml`
    - Backend job: install, run `pytest` with coverage using a Postgres service and a synthetic `TEST_DATABASE_URL`. Frontend job: install, `npm run type-check`, `npm run lint`, `npm run test`, `npm run build`. No secrets hardcoded.
    - _Requirements: 21.4, 23.1, 23.2, 23.3, 24.1_

  - [x] 18.4 Create or update `docs/ENVIRONMENT.md`
    - Table of every new backend and frontend variable (required, default, purpose) with placeholder values only. Document Argon2 memory and time settings for the free tier.
    - _Requirements: 15.6, 24.3_

  - [x] 18.5 Create `docs/KIRO_USAGE.md`
    - Record only real Kiro usage for this spec (requirements, design and tasks files, steering and spec workflow). Do not fabricate entries.
    - _Requirements: 21.6_

- [x] 19. Final verification
  - [x] 19.1 Run backend regression and coverage
    - Run the full backend suite and `pytest --cov=app` from `backend/`. Confirm the Spec 01 tests still pass. Record actual counts, coverage and skipped tests with reasons in `docs/KIRO_USAGE.md` or the spec notes.
    - _Requirements: 21.4, 21.6_
    - **Result:** 178 passed, 0 failed, 0 skipped; 86% line coverage (`pytest --cov=app`).

  - [x] 19.2 Run frontend checks
    - Run `npm run type-check`, `npm run lint`, `npm run test` and `npm run build` from `frontend/`. Fix failures. Confirm the build output contains no token storage writes and the service worker config uses `NetworkOnly` for `/api/`.
    - _Requirements: 14.12, 23.1, 23.2, 23.3, 23.6_
    - **Result:** type-check, lint and build pass; Vitest 22 passed. `dist/sw.js` uses `NetworkOnly` for `/api/`; the only `localStorage` use is the theme preference.

  - [x] 19.3 Run non-destructive live migration verification
    - Run `python scripts/verify_migration.py --live` against the operator-configured development database only after the user confirms the target. Confirm five departments once, tables and unique indexes exist, and revision equals head. Do not downgrade, drop or truncate. If no database URL is configured, record that it was not run.
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5_
    - **Verified 2026-12-03 (run by the user against the Supabase Session pooler):** Alembic revision 0003 (head 0003); PASS revision_is_head, five_departments_once, expected_tables_present, no_out_of_scope_tables.

  - [x] 19.4 Run security checks
    - Confirm no secrets or real credentials in committed files (`.env` ignored, `.env.example` placeholders), no tokens written to browser storage, no password, token or activation link in log output samples, CORS never `*` with credentials, and no complaint endpoint exists. Record results.
    - _Requirements: 2.8, 14.7, 14.9, 15.1, 15.6, 21.5_
    - **Result:** no credential patterns in 198 tracked/untracked files, `.env` git-ignored, CORS wildcard rejected by config validation, no complaint endpoints. Live auth check (14/14) logged no password, email, hash or token.

- [x] 20. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 21. Phase 1 refinement: role-specific login portals
  - [x] 21.1 Enforce portal roles in the backend before issuing tokens
    - Add `portal` (`citizen` default, `department`, `admin`) to the login request. `AuthService.login` checks the database role against `PORTAL_ROLES` before creating a Session; a mismatch returns the generic `INVALID_CREDENTIALS`, sets no cookie and counts in the throttle.
    - _Requirements: 25.4, 25.5, 25.6_
  - [x] 21.2 Write backend tests for every role and portal combination
    - `tests/test_login_portals.py`: 12 role/portal combinations, citizen default, unknown portal rejected (422), wrong portal throttled.
    - _Requirements: 25.4, 25.5, 25.6_
  - [x] 21.3 Implement the three portal screens and portal-aware routing
    - `CitizenLoginPage` (light, registration and guest entries), `DepartmentLoginPage` and `AdminLoginPage` (dark `PortalLayout`, no registration or guest options), all sharing one form. `RequireRole` redirects to the route's portal; `safeReturnTo` keeps `returnTo` inside the portal's area; logout returns to the role's portal; landing page links to all three portals.
    - _Requirements: 25.1, 25.2, 25.3, 25.7, 25.8, 25.9, 25.10_
  - [x] 21.4 Verify the portals
    - Backend 193 passed. Frontend type-check, lint and build pass; Vitest 24 passed. Playwright (Edge, real backend and Supabase): 12 PASS, 4 BLOCKED (staff success paths and staff logout need staff credentials).
    - _Requirements: 25.1, 25.2, 25.3, 25.5, 25.7, 25.8, 25.9, 25.10_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP. Core implementation tasks are never optional.
- Each task references requirement clauses for traceability. Property tests reference the design's numbered Correctness Properties.
- Property tests for rotation and throttle use a fake in-memory repository for speed. One integration test should confirm the real repository meets the same contract.
- The live migration check (19.3) needs explicit user confirmation of the target database.
- Frontend checks are run as single-run commands. Dev servers are started manually by the user.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["1.4", "2.1", "2.2", "3.1", "3.5", "3.7", "3.9"] },
    { "id": 3, "tasks": ["2.3", "3.2", "3.3", "3.4", "3.6", "3.8", "3.10", "4.1", "4.3", "5.1", "5.2"] },
    { "id": 4, "tasks": ["2.4", "4.2", "6.1", "6.4"] },
    { "id": 5, "tasks": ["2.5", "6.2"] },
    { "id": 6, "tasks": ["6.3"] },
    { "id": 7, "tasks": ["6.5", "6.6", "6.7", "6.8", "6.9"] },
    { "id": 8, "tasks": ["7"] },
    { "id": 9, "tasks": ["8.1", "8.2"] },
    { "id": 10, "tasks": ["8.3", "8.4"] },
    { "id": 11, "tasks": ["8.5"] },
    { "id": 12, "tasks": ["8.6", "8.7", "8.8", "9.1", "9.2"] },
    { "id": 13, "tasks": ["9.3"] },
    { "id": 14, "tasks": ["10"] },
    { "id": 15, "tasks": ["11.1"] },
    { "id": 16, "tasks": ["11.2"] },
    { "id": 17, "tasks": ["11.3"] },
    { "id": 18, "tasks": ["11.4"] },
    { "id": 19, "tasks": ["11.5", "12.1"] },
    { "id": 20, "tasks": ["12.2"] },
    { "id": 21, "tasks": ["12.3"] },
    { "id": 22, "tasks": ["13.1"] },
    { "id": 23, "tasks": ["13.2"] },
    { "id": 24, "tasks": ["13.3", "14.1", "14.2", "14.3", "14.4", "14.5", "14.6", "15.1", "15.2", "15.3", "15.4"] },
    { "id": 25, "tasks": ["16.1"] },
    { "id": 26, "tasks": ["16.2"] },
    { "id": 27, "tasks": ["17"] },
    { "id": 28, "tasks": ["18.1", "18.2", "18.3", "18.4", "18.5"] },
    { "id": 29, "tasks": ["19.1", "19.2"] },
    { "id": 30, "tasks": ["19.3", "19.4"] },
    { "id": 31, "tasks": ["20"] }
  ]
}
```
