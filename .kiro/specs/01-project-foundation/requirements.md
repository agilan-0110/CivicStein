# Specification 01 — Project Foundation: Requirements

## Overview

This specification establishes the structural and operational skeleton of CivicStein that every subsequent feature will build upon. It covers backend initialization, frontend initialization, environment configuration, database connectivity, migration tooling, exception handling, logging, health endpoints, CORS, testing infrastructure and CI. It does not cover authentication, complaint reporting, AI pipelines or department workflows.

---

## Requirements

### REQ-01 — Backend Application Initialization

**User story:** As a developer, I need a minimal FastAPI application that starts cleanly, registers all future routers in one place and is deployable to a free Render web service.

**Acceptance criteria:**
1. `backend/app/main.py` creates a FastAPI application instance with title, version and description sourced from configuration.
2. The application mounts the versioned API prefix `/api/v1`.
3. A `GET /api/v1/health` endpoint (liveness) returns HTTP 200 with `{"status": "ok", "version": "<app_version>", "env": "<app_env>"}`. It never queries the database; it confirms only that the process is alive.
4. A `GET /api/v1/ready` endpoint (readiness) returns HTTP 200 when the database connection is reachable, and HTTP 503 when it is not, with `{"status": "ready"|"unavailable", "database": "connected"|"unreachable"}`. These are separate endpoints with distinct purposes.
5. `GET /` at the root returns a minimal JSON response so Render's health checker does not receive a 404.
6. The application starts with `uvicorn` on a port read from the `PORT` environment variable (default 8000), confirming Render's dynamic port injection.
7. The application does not import any module that is absent from `requirements.txt`.
8. AI provider credentials (`GROQ_API_KEY`, `GEMINI_API_KEY`, etc.) are not required for the application to start; they are optional at the foundation stage and validated only when the AI pipeline module is loaded.

### REQ-02 — Core Configuration Module

**User story:** As a developer, I need all runtime configuration read from environment variables through a single validated settings object so that secrets never appear in source code.

**Acceptance criteria:**
1. `backend/app/core/config.py` defines a Pydantic v2 `BaseSettings` subclass named `Settings`.
2. `Settings` exposes at minimum: `APP_NAME`, `APP_VERSION`, `APP_ENV` (`development`|`staging`|`production`), `DEBUG`, `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_KEY`, `FRONTEND_ORIGIN`, `SECRET_KEY`, `ALLOWED_ORIGINS` (comma-separated string parsed to a list). AI provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`) are optional fields with default `""` and are not validated at startup in this specification.
3. `Settings` also exposes database pool configuration as optional fields with safe defaults: `DB_POOL_SIZE: int = 2`, `DB_MAX_OVERFLOW: int = 3`, `DB_POOL_TIMEOUT: int = 30`, `DB_POOL_RECYCLE: int = 1800`. This supports Supabase session pooler connections where the pool size may need to be adjusted.
4. `SUPABASE_SERVICE_KEY` and `SECRET_KEY` are marked sensitive; Pydantic must not include them in `model_dump()` by default (use `exclude` or a custom serializer).
5. A module-level `get_settings()` function returns a cached singleton via `@lru_cache`.
6. `.env.example` documents every variable with a placeholder value and a one-line comment; no real secrets appear in that file.
7. All variables that have no safe default must raise a `ValidationError` on startup if absent.

### REQ-03 — CORS Configuration

**User story:** As a developer, I need CORS restricted to the configured frontend origin so that browser requests from unknown origins are rejected in all environments.

**Acceptance criteria:**
1. `CORSMiddleware` is added to the FastAPI application in `main.py`.
2. Allowed origins are read from `Settings.ALLOWED_ORIGINS`.
3. In `development`, `http://localhost:5173` and `http://localhost:3000` are included automatically.
4. `allow_credentials=True`, `allow_methods=["*"]`, `allow_headers=["*"]` are set.
5. Preflight (`OPTIONS`) requests return the correct CORS headers.
6. A request from an unlisted origin receives a CORS error (no `Access-Control-Allow-Origin` header).

### REQ-04 — Structured Logging

**User story:** As a developer and operator, I need structured JSON logs that capture request context and can be parsed by Render's log aggregator, without logging secrets.

**Acceptance criteria:**
1. `backend/app/core/logging.py` configures the Python root logger using `structlog` or the standard library `logging` with a JSON formatter.
2. Every log record includes `timestamp` (ISO 8601 UTC), `level`, `logger`, `message` and, where available, `request_id`.
3. Log level is read from `Settings.APP_ENV`: `DEBUG` for `development`, `INFO` for all others.
4. Tokens, passwords, raw audio paths and sensitive location data are never logged (documented as a code comment requirement in the logging module).
5. A FastAPI middleware injects a `request_id` (UUID4) into each request and includes it in the response header `X-Request-ID`.
6. Startup and shutdown lifecycle events are logged at `INFO`.

### REQ-05 — Standardized Exception Handling

**User story:** As a frontend developer, I need every backend error to return a predictable JSON envelope so I can write one error-handling path.

**Acceptance criteria:**
1. `backend/app/core/exceptions.py` defines a base `AppError(Exception)` with fields `status_code: int`, `code: str`, `message: str` and optional `detail: Any`.
2. Subclasses cover: `NotFoundError` (404), `ValidationError` (422), `ConflictError` (409), `ForbiddenError` (403), `UnauthorizedError` (401), `ServiceUnavailableError` (503).
3. A global exception handler registered in `main.py` catches `AppError` and returns `{"error": {"code": str, "message": str, "detail": ...}}` with the correct HTTP status.
4. Unhandled `Exception` returns HTTP 500 with `{"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred"}}` and logs the traceback at `ERROR` level (without leaking stack traces to the client in non-debug mode).
5. FastAPI's default `RequestValidationError` is overridden to return the same `{"error": {...}}` envelope with code `VALIDATION_ERROR`.

### REQ-06 — SQLAlchemy Database Connectivity

**User story:** As a developer, I need an async SQLAlchemy engine and session factory wired to Supabase PostgreSQL so that all future repositories share one connection pool.

**Acceptance criteria:**
1. `backend/app/core/database.py` creates an async SQLAlchemy engine using `asyncpg` from `Settings.DATABASE_URL`.
2. The engine uses a connection pool with parameters read from `Settings`: `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`. This supports both direct Supabase connections and session pooler (port 5432 transaction mode or port 6543 session mode) which may require `DB_POOL_SIZE=0` (NullPool) for transaction-mode poolers.
3. A `get_db()` async generator yields a session and ensures the session is closed on exit, for use as a FastAPI `Depends`.
4. `Base` (a `DeclarativeBase` subclass) is importable from this module for all future models.
5. The readiness endpoint (REQ-01.4) uses `get_db` to run `SELECT 1` and reports connectivity.
6. Failed connections do not crash the application on startup; the readiness endpoint reports `unavailable` until the database is reachable.
7. `DATABASE_URL` must use the `postgresql+asyncpg://` scheme; a startup validation check warns if the scheme is wrong.

### REQ-07 — Alembic Migration Configuration

**User story:** As a developer, I need Alembic configured to generate and apply migrations incrementally against the Supabase database, without requiring the full schema upfront.

**Acceptance criteria:**
1. `backend/alembic.ini` is initialized with `script_location = migrations`.
2. `backend/migrations/env.py` reads `DATABASE_URL` from `Settings` (not from `alembic.ini` directly) and targets `Base.metadata` for autogeneration.
3. `backend/migrations/env.py` runs synchronously using **Psycopg 3** (`psycopg[binary]`) as the synchronous migration driver. The `ALEMBIC_DATABASE_URL` env var uses the `postgresql+psycopg://` scheme. If absent, `env.py` derives it from `DATABASE_URL` by replacing `+asyncpg` with `+psycopg`.
4. An initial migration file is generated that creates no application tables (empty migration confirming the toolchain works).
5. `alembic upgrade head` completes without errors against a live Supabase connection.
6. Migration files are committed to version control; `alembic.ini` does not contain the real database URL.

### REQ-08 — Supabase Integration Architecture

**User story:** As a developer, I need a clear, documented boundary between direct SQLAlchemy access (for application data) and the Supabase client SDK (for Storage), so both are usable without confusion.

**Acceptance criteria:**
1. `backend/app/integrations/storage.py` initializes the Supabase Python client using `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`.
2. The module exposes a `get_storage_client()` dependency factory (FastAPI `Depends`-compatible) that returns the initialized client.
3. A module-level docstring documents the boundary: SQLAlchemy for all relational data; Supabase client only for Storage operations.
4. `SUPABASE_SERVICE_KEY` is never logged or included in any response body; the storage module explicitly asserts this in a code comment.
5. The storage module is importable without raising errors when `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` are set; it raises a clear `ConfigurationError` if they are absent.

### REQ-09 — Frontend Application Initialization

**User story:** As a developer, I need a Vite + React + TypeScript PWA shell that starts cleanly, enforces type checking and linting, and is deployable as a Render static site.

**Acceptance criteria:**
1. `frontend/` is initialized with Vite's `react-ts` template.
2. Tailwind CSS v3 and shadcn/ui are configured; a minimal `tailwind.config.ts` exists.
3. `vite-plugin-pwa` is configured with a minimal `manifest.json` (name, short_name, icons, theme_color, background_color, display: standalone).
4. `tsconfig.json` has `strict: true`, `noUnusedLocals: true`, `noUnusedParameters: true`.
5. ESLint with `@typescript-eslint` is configured; `npm run lint` exits zero on a clean project.
6. `npm run type-check` (mapped to `tsc --noEmit`) exits zero on a clean project.
7. `npm run build` produces a deployable `dist/` directory; Vite's base path is configurable via `VITE_BASE_URL` for Render.
8. `frontend/src/services/api.ts` exports a typed `apiClient` using `fetch` or `axios` with `VITE_API_BASE_URL` as the base, and includes request/response interceptors for error normalization matching REQ-05's error envelope.
9. The frontend dev server proxies `/api` to the backend for local development.

### REQ-10 — Frontend Environment Configuration

**User story:** As a developer, I need frontend environment variables documented and injected at build time, following Vite conventions, without leaking backend secrets.

**Acceptance criteria:**
1. `frontend/.env.example` documents `VITE_API_BASE_URL`, `VITE_APP_NAME`, `VITE_APP_VERSION` and `VITE_ENABLE_DEVTOOLS`. The `VITE_MAPBOX_TOKEN` placeholder is removed; OpenStreetMap requires no token and no token scaffold is needed at this stage.
2. Only `VITE_`-prefixed variables are used; no backend secrets (database URLs, service keys, API keys) appear in any frontend file or build output.
3. `frontend/src/config.ts` exports typed constants read from `import.meta.env` with safe fallbacks.

### REQ-11 — Backend pytest Infrastructure

**User story:** As a developer, I need a pytest suite that can run against an isolated test database and confirm that the application starts, the health endpoint responds and exception handling works correctly.

**Acceptance criteria:**
1. `backend/tests/conftest.py` provides an `app` fixture (the FastAPI app), an async `client` fixture using `httpx.AsyncClient` and an `async_db` fixture that creates tables and tears them down.
2. `backend/tests/test_health.py` asserts `GET /api/v1/health` returns 200 with `{"status": "ok"}`.
3. `backend/tests/test_exceptions.py` asserts that a deliberately raised `NotFoundError` returns 404 with the expected error envelope, and that an unhandled exception returns 500 with no stack trace in the body.
4. `pytest.ini` or `pyproject.toml` configures `asyncio_mode = auto`, test paths and coverage reporting.
5. `pytest --co` (collect-only) exits zero; all tests are discoverable.
6. Tests use an in-memory or test-schema Supabase/PostgreSQL connection isolated from production data; test credentials come from environment variables (`TEST_DATABASE_URL`).

### REQ-12 — GitHub CI Workflow

**User story:** As a developer, I need every push and pull request to run backend tests and frontend type/lint checks automatically.

**Acceptance criteria:**
1. `.github/workflows/ci.yml` defines a workflow triggered on `push` and `pull_request` to `main` and `develop`.
2. The workflow has two jobs: `backend` and `frontend`, running in parallel.
3. `backend` job: checks out code, sets up Python 3.11, installs dependencies from `requirements.txt`, runs `pytest` with coverage, fails the build if any test fails.
4. `frontend` job: checks out code, sets up Node 20, runs `npm ci`, runs `npm run type-check` and `npm run lint`, fails the build if either exits non-zero.
5. Secrets required for tests (`TEST_DATABASE_URL`, etc.) are injected as GitHub Actions secrets, not hardcoded.
6. The workflow file contains no real credentials or connection strings.

### REQ-13 — Secure Secret Management

**User story:** As a developer and operator, I need a documented and enforced approach to secrets so that no credential is ever committed to the repository.

**Acceptance criteria:**
1. `.gitignore` already excludes `.env` and `.env.*` (excluding `.env.example`); this is verified and documented. The `.kiro/` directory and all its subdirectories (steering, specs, hooks) are explicitly tracked by Git — `.gitignore` must not exclude them. A `.kiro/.gitkeep` or the presence of committed files inside `.kiro/` confirms tracking.
2. `docs/ENVIRONMENT.md` documents every environment variable, its purpose, where to obtain it, whether it is required or optional, and its safe default where one exists.
3. `backend/app/core/security.py` provides utility functions used across the application: `hash_password`, `verify_password` (Argon2), `generate_secure_token` (cryptographically random, ≥256 bits, URL-safe base64) and `hash_token` (SHA256 hex digest). These are foundational and used starting with the auth feature; they must exist in the foundation to avoid circular imports later.
4. `backend/app/core/security.py` explicitly documents that `SUPABASE_SERVICE_KEY` and `SECRET_KEY` must never appear in logs, error responses or any client-facing output.
5. A pre-commit note in `docs/ENVIRONMENT.md` recommends using `git-secrets` or `gitleaks` to prevent accidental commits; installation is not mandatory for the demo.
6. The workspace root contains a `LICENSE` file with the MIT License text. No paid services, third-party SDKs or dependencies with incompatible licenses are introduced.

---

## Out of Scope for This Specification

- Authentication and authorization (JWT issuance, login, role enforcement)
- Complaint submission, evidence upload or tracking
- AI pipeline components (Whisper, Gemini, embeddings, RAG, graph)
- Department workflows, task management or SLA policies
- Notifications, analytics or community features
- Production-grade secrets rotation or vault integration
- Any table beyond what Alembic requires to confirm the toolchain (the initial empty migration)
