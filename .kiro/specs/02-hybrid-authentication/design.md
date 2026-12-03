# Design Document

## Overview

This design implements hybrid authentication (guest token utilities + registered-user email/password auth) and the first real frontend screens for CivicStein, on top of the Spec 01 foundation (FastAPI, async SQLAlchemy 2, Alembic at head `0001`, Argon2/SHA-256 primitives in `core/security.py`, the `{"error":{code,message,detail}}` envelope, JSON logging with redaction, request IDs).

Two new Alembic revisions are added incrementally:

- **`0002`** — `departments` (seeded with the 5 fixed domains) and `users`.
- **`0003`** — `sessions`, `activation_tokens`, `login_throttle_counters`, `audit_logs`.

Four new backend modules are added under `backend/app/modules/`: `departments`, `users`, `auth`, `audit`, each following `router.py` / `schemas.py` / `models.py` / `service.py` / `repository.py`. A new `backend/app/intelligence`-sibling concern, token/guest utilities, lives in `backend/app/modules/auth/tokens.py` (reusable by later specs) rather than `core/security.py`, since `core/security.py` is explicitly scoped to low-level crypto only (no JWT, no guest-credential binding logic).

The browser session model is: a short-lived JWT **access token held only in JavaScript memory**, and a rotating opaque **refresh token in an HttpOnly cookie** scoped to `/api/v1/auth`, protected by a header-based CSRF check. Login throttling and refresh/session state live in PostgreSQL only — no Redis, matching the zero-incremental-cost and "no Redis/Celery" steering constraints.

Frontend: a new Vite + React + TypeScript + Tailwind + shadcn/ui PWA is scaffolded under `frontend/`, implementing Landing, Login, Citizen Registration, Activation, Citizen Home, Citizen Profile, Official layout, and Administration layout (users + departments), per `docs/design/SCREEN_MANIFEST.md` and `docs/design/IMPLEMENTATION_BACKLOG.md`.

## Architecture

```mermaid
flowchart TB
    subgraph Browser
        WA[React PWA<br/>Access token in memory]
        SW[Service Worker<br/>NetworkOnly for /api/*]
    end

    subgraph FastAPI["FastAPI app (modular monolith)"]
        MW[CORS + RequestID middleware]
        AR[auth router<br/>/api/v1/auth/*]
        UR[users router<br/>/api/v1/users/*]
        ADR[admin/departments routers<br/>/api/v1/admin/*]
        AS[AuthService]
        US[UsersService]
        DS[DepartmentsService]
        AUS[AuditService]
        DEPS[Authz dependencies<br/>require_roles / require_department_scope]
    end

    subgraph DB["PostgreSQL (Supabase)"]
        T1[(departments)]
        T2[(users)]
        T3[(sessions)]
        T4[(activation_tokens)]
        T5[(login_throttle_counters)]
        T6[(audit_logs)]
    end

    WA -- "fetch, credentials: same-origin, Access-Token header" --> MW
    MW --> AR & UR & ADR
    AR --> DEPS --> AS
    UR --> DEPS --> US
    ADR --> DEPS --> US & DS & AUS
    AS --> T2 & T3 & T4 & T5
    US --> T2
    DS --> T1
    AUS --> T6
    SW -. does not cache .-> MW
```

### Module layout

```
backend/app/modules/
  departments/
    router.py       # GET /api/v1/admin/departments (also reachable by non-admin, read-only)
    schemas.py       # DepartmentRead, DepartmentReadWithCounts
    models.py        # Department ORM model
    repository.py    # list_all(), get_by_id(), with_user_counts()
    service.py        # thin pass-through; no business rules beyond read
  users/
    router.py        # GET /auth/me, PATCH /users/me, GET/POST/PATCH /admin/users, admin actions
    schemas.py        # UserRead, UserUpdateMe, AdminUserCreate, AdminUserUpdate, AdminUserList
    models.py        # User ORM model (role enum, department_id FK)
    repository.py    # CRUD + filtered/paginated search
    service.py        # profile update rules, admin provisioning rules, deactivate/reactivate/reissue
  auth/
    router.py        # register, login, refresh, logout, activate, change-password
    schemas.py        # RegisterRequest, LoginRequest, TokenResponse, ActivateRequest, ChangePasswordRequest
    models.py        # Session, ActivationToken, LoginThrottleCounter ORM models
    repository.py    # session/activation/throttle persistence, atomic claim/rotate operations
    service.py        # AuthService: register, login, refresh rotation, logout, activate, change-password
    jwt.py            # encode_access_token / decode_access_token (PyJWT wrapper)
    tokens.py        # GuestCredential utilities (REQ-A02) — generate, hash, verify, bind-to-resource
    dependencies.py  # get_current_user, require_roles(*roles), require_department_scope(...)
    password_policy.py  # validate_password(), common-password list loader
  audit/
    models.py        # AuditLog ORM model
    schemas.py        # AuditLogRead (internal use / future admin viewer)
    repository.py    # insert_within_transaction(session, ...)
    service.py        # record(actor_id, action_code, target_id, request_id, detail) — no own transaction
```

`auth`, `users`, `departments` depend on `audit` (one-directional) to avoid circular imports. `audit` depends on nothing in `modules/`. `core/security.py` keeps only Argon2 + generic SHA-256/CSPRNG primitives; `auth/jwt.py` and `auth/tokens.py` build on top of it.

## Components and Interfaces

### JWT (`auth/jwt.py`)

```python
def encode_access_token(*, user_id: UUID, role: str, department_id: UUID | None,
                         session_id: UUID, ttl_seconds: int) -> str: ...

def decode_access_token(token: str) -> AccessTokenClaims:
    """Raises UnauthorizedError on any invalid/expired/wrong-alg token."""
```

Claims: `sub` (user id), `role`, `dept` (nullable), `sid` (session id), `iat`, `exp`, `jti` (unique token id). No email, password, or hash. Signing uses `HS256` only; `decode` passes `algorithms=["HS256"]` explicitly to PyJWT so `alg=none` and any other algorithm are rejected by the library itself — this is the REQ-A06.6 control point. The signing key is `settings.secret_key` (existing `SECRET_KEY` SecretStr), reused rather than introducing a second secret, keeping cost and config surface minimal.

### Password policy (`auth/password_policy.py`)

`validate_password(password: str, *, email: str, display_name: str) -> list[str]` returns a list of violated rule codes (empty list = valid): `too_short`, `too_long`, `matches_identity`, `common_password`. The common-password list (>=1000 entries) ships as `backend/app/modules/auth/common_passwords.txt`, loaded once at import time into a `frozenset`.

### Guest credential utilities (`auth/tokens.py`)

Reusable by the Spec 03 complaint module; this spec ships only the utility, no guest-facing endpoint.

```python
def generate_guest_credential() -> str:
    """256-bit CSPRNG token. Delegates to core.security.generate_secure_token(32)."""

def hash_guest_credential(token: str) -> str:
    """SHA-256 hex digest. Delegates to core.security.hash_token."""

def bind_credential_to_resource(token_hash: str, resource_id: UUID) -> str:
    """Return a composite binding digest: sha256(token_hash || ':' || str(resource_id))."""

def verify_guest_credential(token: str, stored_binding_digest: str, resource_id: UUID) -> bool:
    """Recompute the binding digest for (token, resource_id) and compare in constant time
    against stored_binding_digest. Returns False for any other resource_id."""

def extract_guest_credential_from_header(authorization_header: str | None) -> str | None:
    """Parse 'Bearer <token>' from the Authorization header only. Never reads query
    strings or path segments. Returns None if absent or malformed."""
```

Binding to a specific resource id (rather than storing a bare token hash) satisfies REQ-A02.7: verification against a different resource id always fails even with the correct token, because the digest input changes.

### Authorization dependencies (`auth/dependencies.py`)

```python
async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """Decode Access-Token header (NOT cookie), re-fetch User by claims.sub, verify
    session is not revoked and user.is_active. Raises UnauthorizedError (401) otherwise.
    Role/department are read fresh from the DB row, not from the token, per REQ-A11.6."""

def require_roles(*roles: Role) -> Callable:
    """FastAPI dependency factory. Raises ForbiddenError (403) if current user's role
    (from DB, via get_current_user) is not in roles."""

def require_department_scope(resource_department_id_getter: Callable) -> Callable:
    """For officials/supervisors: 404 (not 403) if resource_department_id != caller's
    department. Admin bypasses. Used by Department-scoped resource routes once they
    exist in later specs; exercised here only by the authorization-matrix test harness
    and by any Spec-02 admin routes that happen to be department-scoped."""
```

The **authorization matrix** itself is one declarative table in `auth/dependencies.py`:

```python
AUTHORIZATION_MATRIX: list[AuthzRule] = [
    AuthzRule(route_group="auth_me",        roles={"citizen","official","supervisor","admin"}, department_scoped=False),
    AuthzRule(route_group="users_me",       roles={"citizen","official","supervisor","admin"}, department_scoped=False),
    AuthzRule(route_group="admin_users",    roles={"admin"},                                   department_scoped=False),
    AuthzRule(route_group="admin_departments_read",  roles={"citizen","official","supervisor","admin"}, department_scoped=False),
    AuthzRule(route_group="admin_departments_counts", roles={"admin"},                          department_scoped=False),
]
```

Tests enumerate every `(role, route_group)` pair against this table (Correctness Property 9).

### Rate limiting (`auth/repository.py`, table `login_throttle_counters`)

No Redis. A row per `(scope, key_hash, window_start)` where `scope` is `"email_ip"` or `"ip"`. Each failed login does an atomic upsert:

```sql
INSERT INTO login_throttle_counters (scope, key_hash, window_start, attempt_count)
VALUES (:scope, :key_hash, :window_start, 1)
ON CONFLICT (scope, key_hash, window_start)
DO UPDATE SET attempt_count = login_throttle_counters.attempt_count + 1
RETURNING attempt_count;
```

`window_start` is the current time floored to the configured window (default 15 min), giving a fixed-window counter with no background sweeper needed (free-tier friendly); old rows are harmless and may be pruned opportunistically on write (`DELETE ... WHERE window_start < now() - 2 * window`). `key_hash` is `hash_token(normalized_email + ":" + client_ip)` for the `email_ip` scope and `hash_token(client_ip)` for the `ip` scope — emails are never stored in plaintext in counters (REQ-A07.6). A successful login issues a `DELETE` for the matching `email_ip` row (reset).

### Refresh rotation and reuse detection (`auth/service.py`, table `sessions`)

Each `sessions` row stores: `id`, `user_id`, `token_family_id` (UUID, constant across rotations within one login lineage), `current_token_hash` (SHA-256 of the *currently valid* refresh token), `rotation_counter`, `expires_at` (absolute 30-day session cap), `refresh_expires_at` (rolling 7-day), `revoked_at` (nullable), `created_at`.

Algorithm for `POST /auth/refresh`:

1. Hash the presented refresh token; `SELECT ... FOR UPDATE` the session row by `(token_family_id, current_token_hash)` match — read-then-check, but the *write* that follows is a single conditional `UPDATE`.
2. If no row matches `current_token_hash` for that family, or the row is revoked/expired, or `refresh_expires_at`/`expires_at` has passed → `UnauthorizedError`, clear cookie. If a row for that family exists but with a **different, newer** `current_token_hash` (i.e., the presented token was already rotated away), this is a **reuse** — revoke every session row sharing `token_family_id`, return 401, clear cookie.
3. Otherwise, atomically:
   ```sql
   UPDATE sessions
   SET current_token_hash = :new_hash, rotation_counter = rotation_counter + 1,
       refresh_expires_at = :new_refresh_expiry
   WHERE id = :id AND current_token_hash = :old_hash
   RETURNING id;
   ```
   The `WHERE current_token_hash = :old_hash` clause is what makes concurrent refresh safe (REQ-A08.6): two concurrent requests presenting the same old hash race on this single-row `UPDATE`; only one `UPDATE` can match (the other sees 0 rows affected after the first commits) and is treated as "already used" → reuse-detection path for the loser, which is exactly the REQ-A08.4 behavior reused for REQ-A08.6.
4. Issue a new access token and a new opaque refresh token; set the new `Refresh_Cookie`.

Logout (`POST /auth/logout`) sets `revoked_at = now()` on the session identified by the presented refresh token's hash (or does nothing if the cookie is missing/invalid) and always returns 204 with the cookie cleared.

### Cookie and CSRF strategy

- `Refresh_Cookie`: `HttpOnly`, `Path=/api/v1/auth`, `Max-Age` = refresh token lifetime (7 days default), `Secure` and `SameSite` from settings (`COOKIE_SECURE`, `COOKIE_SAMESITE`). Default `Secure=true`. Because the frontend (Render static site) and backend (Render web service) are different origins, `SameSite=None` is required in non-development environments for the cookie to be sent cross-site; this requires `Secure=true` (browsers reject `SameSite=None` without `Secure`). In `development`, `SameSite=Lax` and `Secure=false` are permitted for local HTTP. Startup validation (already partially present in `config.py`'s production checks) is extended: if `APP_ENV != "development"` and `COOKIE_SECURE` is false, or `COOKIE_SAMESITE == "None"` and `COOKIE_SECURE` is false, the app refuses to start (`ConfigurationError`).
- CSRF: a `csrf_token` is returned in the JSON body of `/auth/login` and `/auth/refresh` responses (not a separate readable cookie, to avoid a second cross-site cookie) and the **session row** also stores `csrf_token_hash`. The frontend keeps this value in memory alongside the access token and sends it as the `X-CSRF-Token` header on `/auth/refresh` and `/auth/logout`. The server compares `hash_token(header_value)` to the session's `csrf_token_hash` in constant time; mismatch or absence → 403. This is a **session-bound token**, not classic double-submit cookie, because double-submit requires a *second*, script-readable cookie, which is unnecessary complexity here — the access token is already in memory, so carrying the CSRF token alongside it is equally simple and avoids a readable cookie.
- `Origin` header allow-list check: for `/auth/refresh` and `/auth/logout`, the `Origin` header (when present) must be in `settings.allowed_origins_list`; otherwise 403. Absent `Origin` (e.g., some same-origin server-rendered cases) is allowed through to the CSRF-token check, which still applies.
- All `/api/v1/auth`, `/api/v1/users`, `/api/v1/admin` responses get `Cache-Control: no-store` via a small response middleware/dependency.

### Bootstrap CLI (`backend/scripts/bootstrap_admin.py`)

```python
"""
Usage:
  python scripts/bootstrap_admin.py --email admin@example.org
  (or set BOOTSTRAP_ADMIN_EMAIL / BOOTSTRAP_ADMIN_PASSWORD env vars)

Prompts for password with getpass if not supplied via env var.
Applies the same password policy as registration. Exits 0 and prints
"No changes: admin already exists" if an admin with that email exists.
Writes an audit_logs row with actor_type='system' on creation.
Never prints the password or hash.
"""
```

Implementation: builds its own short-lived async engine/session from `get_settings()` (same `DATABASE_URL`), calls `UsersRepository.get_by_normalized_email`, and on absence calls `AuthService.create_admin_directly(email, password)` (a service method distinct from the HTTP-facing `register`, bypassing the "citizen only" rule deliberately, used only by this script and nowhere reachable from a route).

## Data Models

### `departments` (migration `0002`)

| column | type | notes |
|---|---|---|
| id | UUID PK | default `gen_random_uuid()` |
| name | text UNIQUE NOT NULL | one of the 5 fixed names |
| created_at | timestamptz NOT NULL | UTC |

Seed data (5 rows) is inserted via `op.bulk_insert` using fixed, hardcoded UUIDs (not `gen_random_uuid()`), so re-running the seed with an `ON CONFLICT (name) DO NOTHING`-equivalent (`sqlalchemy` `insert().on_conflict_do_nothing()` is Postgres-dialect specific and acceptable here) leaves exactly 5 rows with unchanged IDs (REQ-A01.6).

### `users` (migration `0002`)

| column | type | notes |
|---|---|---|
| id | UUID PK | |
| email | text UNIQUE NOT NULL | stored normalized (trim + lowercase); uniqueness is therefore naturally case-insensitive without a functional index |
| password_hash | text NULL | null until activation |
| display_name | text NOT NULL | |
| role | enum(`citizen`,`official`,`supervisor`,`admin`) NOT NULL | |
| department_id | UUID NULL FK -> departments.id | NOT NULL enforced in app layer for `official`/`supervisor`; NULL enforced for `citizen`/`admin` via a CHECK constraint: `CHECK ((role IN ('official','supervisor')) = (department_id IS NOT NULL))` |
| preferred_language | enum(`en`,`ta`) NOT NULL DEFAULT 'en' | |
| is_active | boolean NOT NULL DEFAULT true | false for provisioned-but-not-activated users |
| password_updated_at | timestamptz NULL | used for Argon2 rehash bookkeeping (optional, informational) |
| created_at / updated_at | timestamptz NOT NULL | UTC |

### `sessions`, `activation_tokens`, `login_throttle_counters`, `audit_logs` (migration `0003`)

**sessions**: `id`, `user_id` FK, `token_family_id` UUID, `current_token_hash` text, `csrf_token_hash` text, `rotation_counter` int DEFAULT 0, `created_at`, `refresh_expires_at`, `expires_at` (absolute cap), `revoked_at` NULL. Index on `(token_family_id)`, unique index on `current_token_hash`.

**activation_tokens**: `id`, `user_id` FK, `token_hash` text UNIQUE, `expires_at`, `used_at` NULL, `created_at`. Only the latest non-superseded, unused token is valid; reissue sets `used_at = now()` (repurposed as "invalidated") on all prior rows for that user.

**login_throttle_counters**: `scope` enum(`email_ip`,`ip`), `key_hash` text, `window_start` timestamptz, `attempt_count` int, composite PK `(scope, key_hash, window_start)`.

**audit_logs**: `id`, `actor_user_id` NULL (NULL means `system`), `action_code` text, `target_user_id` NULL FK, `occurred_at` timestamptz, `request_id` text, `detail` JSONB. No update/delete grants at the application layer (no repository method exists for either).

```mermaid
erDiagram
    DEPARTMENTS ||--o{ USERS : "staffs"
    USERS ||--o{ SESSIONS : "has"
    USERS ||--o{ ACTIVATION_TOKENS : "has"
    USERS ||--o{ AUDIT_LOGS : "is target of"
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Token generation enforces minimum entropy

For any requested byte count `n`, `generate_secure_token` returns a token with at least 256 bits of entropy when `n >= 32`, and always raises `ValueError` when `n < 32`.

**Validates: Requirements 2.1, 2.2**

### Property 2: Hash determinism and format

For any input string, `hash_token` applied twice to the same input always returns the same 64-character lowercase hexadecimal string, and different inputs practically never collide within a generated test corpus.

**Validates: Requirements 2.3**

### Property 3: Guest credential resource binding

For any guest token and any two distinct resource identifiers A and B, binding the token to A and then verifying it against A succeeds, while verifying the same token and binding against B always fails.

**Validates: Requirements 2.7**

### Property 4: Registration never grants a non-citizen role

For any registration payload containing arbitrary extra fields (including `role`, `department_id`, `is_active`), the created user's role is always `citizen` and its department is always `None`, or the request is rejected outright.

**Validates: Requirements 3.2, 21.3**

### Property 5: Access token round trip and claim invariants

For any valid `(user_id, role, department_id, session_id)` tuple, encoding and then decoding an access token returns exactly that tuple, and the decoded claims never contain an `email`, `password`, or `password_hash` key. Decoding a token encoded with any algorithm other than the configured one, or with `alg=none`, always raises an authorization error.

**Validates: Requirements 6.5, 6.6**

### Property 6: Refresh rotation is single-use and reuse revokes the family

For any sequence of refresh calls against one token family, at most one call per issued refresh token value ever succeeds; a second presentation of an already-rotated token always fails and revokes every session in that family, including sessions created by earlier successful rotations in the same sequence.

**Validates: Requirements 8.1, 8.4, 8.6**

### Property 7: Password policy predicate correctness

For any candidate password, email, and display name: the policy rejects any password shorter than 12 or longer than 128 characters; rejects any password equal (case-insensitively) to the email local part or display name; rejects any password present in the bundled common-password list; and accepts any other Unicode string regardless of character class composition.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4**

### Property 8: New password cannot equal current password

For any current password and any candidate new password, the change-password operation is rejected when the two are equal, and this rejection is independent of how complex or policy-compliant the password is.

**Validates: Requirements 9.8**

### Property 9: Authorization matrix is enforced for every role/route-group/department combination

For every combination of caller role, route group, and department relation (same department, different department, no department) drawn from the declarative authorization matrix, the resulting status code always matches the matrix: allowed combinations succeed, disallowed non-department-scoped combinations return 403, and disallowed department-scoped combinations for `official`/`supervisor` return 404.

**Validates: Requirements 11.2, 11.3, 11.4, 11.5, 11.7, 11.8**

### Property 10: Profile self-update rejects disallowed fields and changes nothing

For any existing user and any `PATCH /users/me` payload containing at least one of `email`, `role`, `department_id`, `is_active`, or a password field, the request is rejected with 422 and the stored user record is byte-for-byte unchanged afterward, regardless of which allowed fields are also present in the same payload.

**Validates: Requirements 10.3**

### Property 11: Audit detail never contains secret fields

For any privileged action and any before/after field values supplied to the audit writer, the persisted `detail` JSON never contains a key named `password`, `password_hash`, `token`, `activation_token`, or `activation_link`, at any nesting depth.

**Validates: Requirements 13.3**

### Property 12: Log redaction is recursive and selective

For any arbitrarily nested log record (dicts and lists of arbitrary depth) containing one of the configured sensitive keys anywhere within it, the redaction filter replaces that key's value with a fixed redaction marker, while every key not on the sensitive list keeps its original value unchanged.

**Validates: Requirements 15.1, 15.2**

### Property 13: Login throttle trips exactly at threshold and resets on success

For any sequence of simulated failed logins for one `(email, ip)` pair within a single time window, the throttle allows attempts strictly below the configured threshold and rejects with 429 at and beyond the threshold; a single successful login immediately after any failure count resets the counter so the next failure is treated as the first in a fresh window.

**Validates: Requirements 7.2, 7.3, 7.4, 7.5**

**Property reflection notes:** REQ-A08.6 (concurrent refresh) was folded into Property 6 rather than given its own property, because the single-row conditional `UPDATE` makes "concurrent presentation of the same token" a special case of "reuse of an already-rotated token" — both paths are exercised by the same state-machine property with sequences that include simultaneous (same-step) presentations. REQ-A11.8 (404 vs 403) was folded into Property 9 instead of standing alone, since it is one more column in the same authorization-matrix truth table. REQ-A02.4 (constant-time compare) is exercised functionally inside Property 3 (binding/verification correctness) rather than as a separate timing property, since timing itself is not something a generated-input property test can assert; a constant-time implementation (`hmac.compare_digest`) is a code-review/implementation requirement, not a PBT target.

## Error Handling

All new error codes extend the existing `AppError` hierarchy in `core/exceptions.py` and reuse the standard envelope.

| Code | Status | Raised by |
|---|---|---|
| `INVALID_CREDENTIALS` | 401 | login wrong email/password/inactive/no-hash, change-password wrong current password |
| `REGISTRATION_FAILED` | 422 | duplicate email or policy violation at `/auth/register` (same code/shape either way, per REQ-A03.3) |
| `PASSWORD_POLICY_VIOLATION` | 422 | registration, activation, change-password, bootstrap CLI |
| `ACTIVATION_INVALID` | 400 | expired/used/unknown/malformed activation token (single generic code, REQ-A04.6) |
| `TOO_MANY_REQUESTS` | 429 | login throttle, registration rate limit (both send `Retry-After`) |
| `SESSION_INVALID` | 401 | refresh: unknown/expired/revoked/reused token, inactive user |
| `CSRF_FAILED` | 403 | missing/mismatched CSRF header on refresh/logout |
| `ORIGIN_NOT_ALLOWED` | 403 | disallowed `Origin` header on cookie-authenticated routes |
| `FORBIDDEN` (existing) | 403 | role not permitted; admin-only route by non-admin |
| `NOT_FOUND` (existing) | 404 | cross-department access to a department-scoped resource |
| `CONFLICT` (existing) | 409 | self-deactivation, deactivating the last admin |
| `VALIDATION_ERROR` (existing) | 422 | unknown/disallowed fields in any auth/users/admin payload |
| `CONFIGURATION_ERROR` (existing) | 500 | insecure cookie config outside development at startup |

Password-policy violation `detail` is always a list of rule codes (`too_short`, `too_long`, `matches_identity`, `common_password`) — never the password itself, satisfying REQ-A09.5/REQ-A15.5.

## Testing Strategy

**Dual approach.** Unit/example tests cover concrete scenarios, HTTP status/shape, and integration points (DB, cookies, headers). Property tests (Hypothesis, already a transitive-safe addition — pinned `hypothesis` is added as a new direct dev dependency; PyJWT is added as a new direct dependency since `auth/jwt.py` requires it directly rather than transitively) cover the 13 properties above with >=100 examples each.

- **Dependency additions** (compatible with the existing pins): `PyJWT==2.10.1` (pure-Python, no C extension, works with `fastapi==0.115.5`/Python 3.10/3.11), `hypothesis==6.122.3` (dev/test only, added to `requirements.txt` alongside `pytest`). Both have permissive licenses (MIT), zero cost, and no network dependency.
- **Isolated tests** (`pytest`, default run, no network, no live DB): use a disposable in-process SQLite-is-not-used-here-because-Postgres-only-features (JSONB, enums, `gen_random_uuid()`) are required — instead use a dedicated test Postgres schema/database via `TEST_DATABASE_URL` (already defined in `config.py`), wrapped per-test in a transaction that is rolled back (existing `conftest.py` pattern, extended with the new models). Repository-level refresh-rotation and throttle properties use a lightweight **fake in-memory repository** implementing the same interface, so Hypothesis can run hundreds of iterations fast without hitting Postgres per example; one integration test confirms the real repository satisfies the same contract with a handful of examples.
- **Live, non-destructive migration verification** (REQ-A22): a separate script (`backend/scripts/verify_migration.py`), opt-in only (`--live` flag or `CIVICSTEIN_VERIFY_LIVE=1`), runs `alembic upgrade head` against the operator-configured development database, then asserts: exactly 5 department rows, expected tables/unique indexes exist, and `alembic_version` equals head. It never downgrades or truncates. Excluded from `pytest` default collection via a separate `scripts/` location (not under `tests/`) and a top-of-file guard that exits early if the opt-in flag/env var is absent. The downgrade path for `0002`/`0003` is exercised only against the disposable `TEST_DATABASE_URL` schema in isolated tests.
- **Frontend** (REQ-A23): `tsc --noEmit`, ESLint, and a production `vite build` as scripts in `frontend/package.json`, run manually by the developer (not started as a long-lived process by any agent). Vitest + React Testing Library unit tests cover the in-memory token store, the API client's refresh-and-retry interceptor, and the route-guard decision function (a pure function mirroring the backend authorization matrix at the UI-convenience layer). A `localStorage`/`sessionStorage` write-guard test asserts `setItem` is never called with an auth-token-shaped value during a full login + refresh flow (e.g., by spying on `Storage.prototype.setItem`).
- **Security-specific example tests**: IDOR on `/admin/users/{id}` and any future ID-addressable route stub, role-escalation via extra JSON fields on registration and profile update, token replay (reused refresh token), CSRF/Origin rejection, credential redaction in captured log output, and the timing-equalization behavior of login (REQ-A06.2/6.3, asserted via identical response shape across unknown-email vs. wrong-password, not via wall-clock timing).

## Frontend Architecture

### Stack and scaffolding

React 18 + TypeScript (strict) + Vite + Tailwind CSS + shadcn/ui + `vite-plugin-pwa` (Workbox), created fresh under `frontend/` (no existing scaffold). React Router for navigation.

### Feature folder layout

```
frontend/src/
  components/        # shared shadcn/ui-based primitives (Button, Input, Card, etc.)
  features/
    auth/            # LoginForm, RegisterForm, ActivateForm, AuthContext, useAuth
    citizen/         # CitizenHome, CitizenProfile
    department/      # OfficialLayout, OfficialOverview (empty-state only this spec)
    complaints/       # (folder reserved; not populated until Spec 03)
    incidents/        # (folder reserved; not populated until Spec 03+)
    maps/            # (folder reserved)
    notifications/   # (folder reserved)
  layouts/            # PublicLayout, OfficialLayout shell, AdminLayout shell
  hooks/              # useAuth, useApiClient
  services/            # apiClient.ts (fetch wrapper), authService.ts, adminService.ts
  types/               # User, Department, AuthState, ApiError
  utils/               # retryAfter parsing, language toggle
  public/
```

### Auth context and token lifecycle

`AuthContext` holds `{ accessToken: string | null, csrfToken: string | null, user: UserRead | null, status: "loading"|"authenticated"|"anonymous" }` in a React context backed by `useState`/`useRef` — never persisted to any storage API. On app load, a single `POST /auth/refresh` call (with cookies sent automatically by the browser) attempts to restore a session before any protected route renders; while pending, a full-screen loading state is shown (REQ-A20.8). The typed API client (`services/apiClient.ts`) attaches `Authorization: Bearer <accessToken>` and `X-CSRF-Token` on relevant calls, sends `credentials: "same-origin"` (cookie only reaches the API origin's `/api/v1/auth` path), and on a 401 response performs exactly one silent refresh-and-retry before giving up, clearing in-memory state, and navigating to `/login`.

### Routing and guards

```
/                      PublicLayout   Landing            (anyone)
/login                 PublicLayout   Login              (anyone)
/register               PublicLayout   CitizenRegistration (anyone)
/activate               PublicLayout   Activate            (anyone, token in URL fragment)
/citizen                 (guard: citizen)   CitizenHome
/citizen/profile          (guard: citizen)   CitizenProfile
/official                 (guard: official|supervisor)  OfficialLayout > Overview
/admin                     (guard: admin)     AdminLayout > Overview
/admin/users               (guard: admin)     AdminLayout > Users
/admin/departments          (guard: admin)     AdminLayout > Departments
*                          NotAuthorized / NotFound
```

`RequireRole` is a small wrapper component: redirects unauthenticated visitors to `/login?returnTo=<same-origin relative path only>` (rejecting any `returnTo` value that is not a relative path starting with `/`), and renders a "not authorized" screen for an authenticated user whose role doesn't match. It is explicitly documented as convenience-only; every service call still relies on the backend's `require_roles`/`require_department_scope`.

### Design tokens — Graphite & Lime

Tailwind theme extension in `tailwind.config.ts`, mirroring the Stitch "Graphite & Lime" (dark) and "Graphite & Lime Light" design systems referenced in `docs/design/SCREEN_MANIFEST.md`:

- **Colors**: `graphite-900 #171A1F` (dark surface), `graphite-800 #22272E` (dark elevated), `lime-500` accent (primary CTA/active states, exact hex confirmed against the Stitch asset at implementation time), light-mode surfaces `#FFFFFF`/`#F5F7F8`, text `#A4ADB8` (dark secondary) / neutral dark-gray (light secondary). Both themes validated for WCAG 2.1 AA contrast on body text and interactive elements (REQ-A17.5).
- **Typography**: a single geometric sans-serif family for headings/UI (e.g., Inter, self-hosted via `@fontsource` to avoid a third-party font CDN request and keep cost/privacy clean) with a defined type scale (`text-xs` through `text-3xl`).
- **Spacing/radius**: Tailwind defaults extended with a `radius-card` token matching the Stitch card corner radius.
- **Logo**: a geometric network-node SVG icon (`components/BrandMark.tsx`), replacing any "CS" monogram per the implementation backlog (Screen 13 correction).

### Component list (this spec)

`BrandMark`, `PublicLayout` (header/footer + simulated-workflow notice), `LoginForm`, `RegisterForm`, `ActivateForm`, `PasswordPolicyHint`, `CitizenHomeCategoryGrid` (5 domains, no AI/stat fabrication), `EmptyState`, `SafetyNotice`, `CitizenProfileCard`, `ChangePasswordDialog`, `OfficialLayout` (sidebar/breadcrumb/footer, route-derived active state), `AdminLayout` (sidebar/breadcrumb), `AdminUsersTable` (responsive overflow, filters, pagination), `CreateOfficialDialog` (shows activation link once, copy button), `AdminDepartmentsTable` (read-only, no create control), `NotAuthorized`, `LoadingScreen`.

### Service worker

`vite-plugin-pwa` configured with a Workbox runtime caching rule explicitly set to `NetworkOnly` for any request matching `/^\/api\//`, and the global precache manifest excludes API responses entirely. This satisfies REQ-A14.12: no cached response carrying `Authorization` or `Set-Cookie` headers, because `/api/*` is never routed through the cache at all.

### Environment configuration

`frontend/.env.example` defines `VITE_API_BASE_URL=` (placeholder), read by `services/apiClient.ts`; no secret values in the frontend build (the API base URL is not sensitive).

## API Endpoint Table

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/api/v1/auth/register` | none | rate-limited 10/hr/IP |
| POST | `/api/v1/auth/login` | none | sets Refresh_Cookie, returns access token + CSRF token |
| POST | `/api/v1/auth/refresh` | Refresh_Cookie + CSRF header | rotates refresh token |
| POST | `/api/v1/auth/logout` | Refresh_Cookie + CSRF header (best-effort) | always 204 |
| POST | `/api/v1/auth/activate` | none (bearer is the activation token in body) | single use |
| POST | `/api/v1/auth/change-password` | access token | revokes other sessions |
| GET | `/api/v1/auth/me` | access token | |
| PATCH | `/api/v1/users/me` | access token | display_name, preferred_language only |
| GET | `/api/v1/admin/users` | access token, role=admin | paginated/filterable |
| POST | `/api/v1/admin/users` | access token, role=admin | returns activation link once |
| GET | `/api/v1/admin/users/{id}` | access token, role=admin | |
| PATCH | `/api/v1/admin/users/{id}` | access token, role=admin | role/department change revokes sessions |
| POST | `/api/v1/admin/users/{id}/deactivate` | access token, role=admin | |
| POST | `/api/v1/admin/users/{id}/reactivate` | access token, role=admin | |
| POST | `/api/v1/admin/users/{id}/reissue-activation` | access token, role=admin | |
| GET | `/api/v1/admin/departments` | access token, any role | admin gets user counts |

Static routes (`/admin/departments`, `/admin/users`) are registered before any future dynamic `{id}` route per steering; all schemas mark password/token fields `WriteOnly`/excluded from response models so OpenAPI never documents them as returnable.

## Role-specific login portals (Phase 1 refinement, REQ-A25)

| Portal | Route | Theme | Accepted roles | Extras |
|---|---|---|---|---|
| Citizen | `/login` | light-first | `citizen` | registration link, guest report and tracking entries, links to staff portals |
| Department | `/official/login` | dark Graphite & Lime | `official`, `supervisor` | activation-link guidance only |
| Administrator | `/admin/login` | dark Graphite & Lime | `admin` | audit notice only |

- **Backend enforcement.** `LoginRequest.portal` is `citizen`, `department` or `admin` (default `citizen`). `AuthService.login` verifies the password, the active state and then `user.role in PORTAL_ROLES[portal]`, all before a Session or token exists. The role comes from the database row, so a client cannot widen access by choosing a portal. A mismatch is reported as `INVALID_CREDENTIALS` (no role disclosure), sets no Refresh_Cookie and increments the Login_Throttle like any failed login. Portals do not change refresh, logout or per-route authorization, which still read the role from the database on every request.
- **Frontend.** One `PortalLoginForm` serves all three pages. `routeGuard.PORTALS` maps each portal to its login path, area and roles. `RequireRole` sends anonymous users to `PORTALS[portalForRoles(roles)].loginPath`. `safeReturnTo(value, portal)` accepts only same-origin paths inside the portal's area (and never the login path). Console and profile sign-out navigate to `loginPathFor(role)`. Staff portals use `PortalLayout`, which applies the `staff` theme area and has no registration links.