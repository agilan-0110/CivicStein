# Specification 01 — Project Foundation: Design

## Overview

This document translates the foundation requirements into concrete file layouts, module contracts, data-flow decisions and technology choices. It is the authoritative reference for the implementation tasks that follow. All decisions are constrained by the steering files: zero incremental cost, Render free tier, Supabase PostgreSQL with PostGIS and pgvector, FastAPI + Pydantic v2 + SQLAlchemy 2, React + TypeScript + Vite + Tailwind + PWA.

---

## 1. Repository Layout

```
CivicStein/
├── .github/
│   └── workflows/
│       └── ci.yml
├── .kiro/
│   ├── hooks/
│   ├── specs/
│   │   └── 01-project-foundation/
│   │       ├── requirements.md
│   │       ├── design.md
│   │       └── tasks.md
│   └── steering/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── exceptions.py
│   │   │   ├── logging.py
│   │   │   └── security.py
│   │   ├── integrations/
│   │   │   ├── __init__.py
│   │   │   └── storage.py
│   │   └── modules/           # empty __init__.py; populated by later specs
│   │       └── __init__.py
│   ├── migrations/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   │       └── 0001_initial.py
│   ├── tests/
│   │   ├── __init__.py
│   │   ├── conftest.py
│   │   ├── test_health.py
│   │   └── test_exceptions.py
│   ├── alembic.ini
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── public/
│   │   └── icons/             # PWA icons (placeholder PNGs)
│   ├── src/
│   │   ├── components/        # empty; populated by later specs
│   │   ├── config.ts
│   │   ├── main.tsx
│   │   ├── App.tsx
│   │   └── services/
│   │       └── api.ts
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── tailwind.config.ts
│   ├── postcss.config.js
│   ├── eslint.config.js
│   └── .env.example
├── docs/
│   └── ENVIRONMENT.md
├── knowledge/                 # empty; populated by RAG spec
├── .gitignore
├── README.md
├── render.yaml
└── LICENSE
```

---

## 2. Backend Design

### 2.1 Configuration (`core/config.py`)

**Technology choice:** Pydantic v2 `BaseSettings` with `pydantic-settings`. This is already in the stack and handles env-file loading, type coercion and validation in one place.

```
Settings
  APP_NAME: str = "CivicStein"
  APP_VERSION: str = "0.1.0"
  APP_ENV: Literal["development", "staging", "production"] = "development"
  DEBUG: bool = False

  DATABASE_URL: str              # required; must start with postgresql+asyncpg://
  TEST_DATABASE_URL: str = ""    # optional; used only by pytest

  # Database pool — configurable to support Supabase session pooler
  DB_POOL_SIZE: int = 2          # set to 0 for NullPool (transaction-mode pooler)
  DB_MAX_OVERFLOW: int = 3
  DB_POOL_TIMEOUT: int = 30
  DB_POOL_RECYCLE: int = 1800

  SUPABASE_URL: str              # required
  SUPABASE_ANON_KEY: str         # required
  SUPABASE_SERVICE_KEY: str      # required; excluded from serialization

  SECRET_KEY: str                # required; excluded from serialization
  FRONTEND_ORIGIN: str = "http://localhost:5173"
  ALLOWED_ORIGINS: str = ""      # comma-separated; parsed to list in validator

  LOG_LEVEL: str = ""            # overrides APP_ENV-derived level when set

  # AI provider credentials — optional; not required for foundation startup
  GROQ_API_KEY: str = ""         # validated by AI pipeline module, not here
  GEMINI_API_KEY: str = ""       # validated by AI pipeline module, not here
```

`get_settings()` is decorated with `@lru_cache` so the Settings object is instantiated once per process. Tests can override it using `get_settings.cache_clear()` before patching.

`ALLOWED_ORIGINS` is a raw comma-separated string in the env file. A `@field_validator` splits it and merges with `FRONTEND_ORIGIN`, deduplicated. In `development` mode, `http://localhost:5173` and `http://localhost:3000` are always added.

`DATABASE_URL` has a `@field_validator` that raises `ValueError` if the scheme is not `postgresql+asyncpg`.

`SUPABASE_SERVICE_KEY` and `SECRET_KEY` use `model_config = SettingsConfigDict(secrets_dir=..., json_schema_extra={"sensitive": True})` and are excluded from `__repr__` via a custom `__repr__` method on `Settings`.

### 2.2 Application Entry Point (`main.py`)

```
create_app() -> FastAPI
  - instantiates Settings via get_settings()
  - configures structured logging (calls setup_logging())
  - registers CORSMiddleware
  - registers RequestIDMiddleware
  - registers global exception handlers (AppError, RequestValidationError, Exception)
  - includes routers: health_router (prefix /api/v1)
  - logs startup and shutdown via lifespan context manager
  - exposes root GET / -> {"message": "CivicStein API", "docs": "/docs"}
```

`app = create_app()` at module level so `uvicorn backend.app.main:app` works directly.

The lifespan context manager (FastAPI's `@asynccontextmanager lifespan`) handles startup (log info, verify DB connection once) and shutdown (log info, dispose engine). This replaces the deprecated `on_event` hooks.

### 2.3 Logging (`core/logging.py`)

**Technology choice:** Standard library `logging` with a JSON formatter. This avoids adding `structlog` as a dependency while keeping log records machine-parseable on Render. If `structlog` is already in `requirements.txt` by the time this is implemented, use it; otherwise, a lightweight custom `JsonFormatter` is sufficient.

`JsonFormatter` serializes each `LogRecord` to a JSON object with keys: `timestamp`, `level`, `logger`, `message`, `request_id` (from `contextvars`), and any extra fields passed via `extra={}`.

`setup_logging(level: str)` configures the root logger and replaces the default uvicorn formatter.

`RequestIDMiddleware` (a Starlette `BaseHTTPMiddleware`) generates a UUID4 `request_id` per request, stores it in a `ContextVar[str]`, appends `X-Request-ID` to the response, and clears the context var after the response.

**Security note:** A module-level comment in `logging.py` explicitly lists the field names that must never appear in log records: `password`, `token`, `secret`, `key`, `audio_path`, `location`.

### 2.4 Exception Handling (`core/exceptions.py`)

Exception hierarchy:

```
AppError(Exception)
  .status_code: int
  .code: str
  .message: str
  .detail: Any | None

  NotFoundError(AppError)       status_code=404, code="NOT_FOUND"
  ConflictError(AppError)       status_code=409, code="CONFLICT"
  ForbiddenError(AppError)      status_code=403, code="FORBIDDEN"
  UnauthorizedError(AppError)   status_code=401, code="UNAUTHORIZED"
  ServiceUnavailableError(AppError) status_code=503, code="SERVICE_UNAVAILABLE"
  AppValidationError(AppError)  status_code=422, code="VALIDATION_ERROR"
  ConfigurationError(AppError)  status_code=500, code="CONFIGURATION_ERROR"
```

Note: `AppValidationError` is named to avoid shadowing Pydantic's `ValidationError`.

Error response envelope (all errors):

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "The requested resource was not found.",
    "detail": null
  }
}
```

Three handlers registered in `main.py`:

1. `app_error_handler(request, exc: AppError)` — returns `JSONResponse` with `exc.status_code` and the envelope.
2. `validation_error_handler(request, exc: RequestValidationError)` — reformats Pydantic's error list into the envelope with `code="VALIDATION_ERROR"`.
3. `unhandled_error_handler(request, exc: Exception)` — logs the traceback at ERROR level; returns HTTP 500 with generic message; in `DEBUG` mode only, includes the exception type in `detail`.

### 2.5 Database (`core/database.py`)

**Technology choice:** `sqlalchemy[asyncio]` with `asyncpg` driver. This matches the steering file's requirement for async SQLAlchemy 2.

```python
def _make_engine(settings: Settings) -> AsyncEngine:
    # Base kwargs supported by all pool configurations
    kwargs: dict = {
        "echo": settings.DEBUG,
    }
    if settings.DB_POOL_SIZE == 0:
        # Transaction-mode pooler (NullPool): do not pass pool_size, max_overflow
        # or pool_timeout — these are not accepted by NullPool and will raise.
        # Also disable asyncpg's prepared-statement cache, which is incompatible
        # with PgBouncer transaction mode.
        kwargs["poolclass"] = NullPool
        kwargs["connect_args"] = {"statement_cache_size": 0}
    else:
        # Direct connection or session pooler: use SQLAlchemy's built-in pool.
        kwargs["pool_size"] = settings.DB_POOL_SIZE
        kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW
        kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT
        kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE
    return create_async_engine(settings.DATABASE_URL, **kwargs)
```

**Supabase connection options:** Supabase provides three distinct connection methods, each with its own hostname and port as shown in the project's Connect dialog:

- **Direct connection** — the `db.<project-ref>.supabase.co` host on port 5432. Standard PostgreSQL; persistent connections; use `DB_POOL_SIZE=2, DB_MAX_OVERFLOW=3`. Recommended for the initial implementation.
- **Session pooler** — the `aws-0-<region>.pooler.supabase.com` host on port 5432. PgBouncer in session mode; each client connection maps to a server connection for its lifetime; compatible with prepared statements. Use `DB_POOL_SIZE=2` as with direct connections.
- **Transaction pooler** — the `aws-0-<region>.pooler.supabase.com` host on port 6543. PgBouncer in transaction mode; connections are returned to the pool between transactions; requires `DB_POOL_SIZE=0` (NullPool) and `statement_cache_size=0` in the asyncpg connect args to disable prepared statements.

The hostname, username and exact port for each mode are obtained from the project's **Connect** dialog in the Supabase dashboard — do not guess or construct them. The direct connection is preferred for the initial implementation; switch to a pooler only when connection limits become a concern.

```python
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

class Base(DeclarativeBase):
    pass
```

The readiness check runs `await session.execute(text("SELECT 1"))` inside a `try/except` and returns `503` with `{"status": "unavailable", "database": "unreachable"}` on any exception.

### 2.6 Security Utilities (`core/security.py`)

This module contains only cryptographic primitives. No JWT logic yet (that belongs to the auth spec).

```python
def hash_password(plain: str) -> str
    # argon2-cffi PasswordHasher().hash(plain)

def verify_password(plain: str, hashed: str) -> bool
    # argon2-cffi PasswordHasher().verify(hashed, plain)
    # returns False on VerifyMismatchError, re-raises on other errors

def generate_secure_token(nbytes: int = 32) -> str
    # secrets.token_urlsafe(nbytes) -> 32 bytes = 256 bits = 43-char URL-safe base64 string

def hash_token(token: str) -> str
    # hashlib.sha256(token.encode()).hexdigest()
```

`nbytes=32` satisfies the ≥256-bit requirement from the security steering file (256 bits = 32 bytes).

### 2.7 Supabase Storage Integration (`integrations/storage.py`)

```python
def get_supabase_client() -> Client:
    # returns supabase.create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
    # cached as a module-level singleton after first call
    # raises ConfigurationError only when called — not at import time or app startup
    # the health endpoint never calls this; the app starts without Supabase credentials

def get_storage_client() -> StorageClient:
    # returns get_supabase_client().storage
    # used only by evidence upload and other Storage operations (future specs)
```

The module-level docstring states the architectural boundary explicitly:

> All relational application data (complaints, users, incidents, tasks, etc.) is accessed exclusively through SQLAlchemy sessions obtained via `get_db()`. The Supabase Python client in this module is used exclusively for Supabase Storage operations (upload, download, signed URL generation, deletion). Do not use `supabase.table()` or `supabase.rpc()` from application code — use SQLAlchemy instead.

### 2.8 Health Router

`backend/app/modules/health/router.py` (or inline in `main.py` for the foundation):

```
GET /api/v1/health   — LIVENESS
  -> 200 {"status": "ok", "version": APP_VERSION, "env": APP_ENV}
  # Never queries the database. Returns 200 as long as the Python process is running.
  # Render uses this to decide whether to restart the container.

GET /api/v1/ready    — READINESS
  -> 200 {"status": "ready",      "database": "connected"}    # SELECT 1 succeeded
  -> 503 {"status": "unavailable","database": "unreachable"}  # any DB exception
  # Queries the database on every call. Returns 503 until the DB is reachable.
  # Render uses this to decide whether to route traffic to the instance.
```

These are separate endpoints with distinct purposes. The liveness endpoint must never be blocked by a database failure — a process that is alive but whose DB is temporarily unreachable should still report `health: ok` while `ready` reports `unavailable`.

### 2.9 Alembic Configuration

`alembic.ini` sets `sqlalchemy.url = driver://user:pass@host/db` as a placeholder; the actual URL is injected by `migrations/env.py` from `Settings`.

`migrations/env.py` uses **Psycopg 3** (`psycopg[binary]`) as the synchronous migration driver. Psycopg 3 is preferred over psycopg2 for its active maintenance, better async support and native binary protocol. The `ALEMBIC_DATABASE_URL` env var uses the `postgresql+psycopg://` scheme. If absent, `env.py` derives it from `DATABASE_URL` by replacing `+asyncpg` with `+psycopg`.

```python
# migrations/env.py — URL derivation
alembic_url = settings.ALEMBIC_DATABASE_URL or settings.DATABASE_URL.replace(
    "postgresql+asyncpg://", "postgresql+psycopg://"
)
sync_engine = create_engine(alembic_url)
```

`target_metadata = Base.metadata` enables autogeneration from SQLAlchemy models.

The initial migration `0001_initial.py` contains empty `upgrade()` and `downgrade()` functions — it confirms that Alembic can connect, read the config and apply a no-op migration cleanly.

### 2.10 Dockerfile

```dockerfile
FROM python:3.11.9-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
```

A pinned patch version (`3.11.9-slim`) is used rather than `3.11-slim` to ensure reproducible builds. The `${PORT:-8000}` default allows local `docker run` without setting `PORT`.

### 2.11 render.yaml

```yaml
services:
  - type: web
    name: civicstein-api
    runtime: python
    rootDir: backend
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    envVars:
      - key: APP_ENV
        value: production
      # All secrets and URLs are set in the Render dashboard, not here.
      # Set DATABASE_URL, SECRET_KEY, SUPABASE_URL, SUPABASE_ANON_KEY,
      # SUPABASE_SERVICE_KEY and FRONTEND_ORIGIN in the Render environment tab.

  - type: static
    name: civicstein-web
    rootDir: frontend
    buildCommand: npm ci && npm run build
    staticPublishPath: dist
    envVars:
      - key: VITE_API_BASE_URL
        # Set this to the actual deployed backend URL in the Render dashboard.
        # Example: https://<your-service-name>.onrender.com/api/v1
        value: https://<your-civicstein-api-service>.onrender.com/api/v1
```

---

## 3. Frontend Design

### 3.1 Vite + React + TypeScript Setup

Vite `react-ts` template as the base. Key configuration decisions:

- `tsconfig.json`: `strict: true`, `noUnusedLocals: true`, `noUnusedParameters: true`, `target: ES2020`, `lib: ["ES2020", "DOM", "DOM.Iterable"]`.
- Path alias: `@` maps to `src/` via `vite.config.ts` `resolve.alias` and `tsconfig.json` `paths`.
- Vite dev server proxy: requests to `/api` are proxied to `http://localhost:8000` to avoid CORS issues during local development.

### 3.2 Tailwind CSS and shadcn/ui

Tailwind v3 with PostCSS. `tailwind.config.ts` configures `content` paths to cover `./src/**/*.{ts,tsx}`. shadcn/ui is initialized with `components.json`; the design system (color tokens, border radius) is set at this stage and held stable across later specs.

A minimal `src/index.css` imports Tailwind's directives (`@tailwind base/components/utilities`) and the shadcn CSS variables.

### 3.3 PWA Configuration (`vite-plugin-pwa`)

```typescript
// vite.config.ts (pwa section)
VitePWA({
  registerType: 'autoUpdate',
  manifest: {
    name: 'CivicStein',
    short_name: 'CivicStein',
    description: 'Connecting failures. Reviving cities.',
    theme_color: '#1e40af',
    background_color: '#ffffff',
    display: 'standalone',
    start_url: '/',
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
  },
  workbox: {
    globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
  },
})
```

Placeholder icon files (solid color PNGs) are committed to `public/icons/` for now; real assets come in a later design pass.

### 3.4 API Client (`src/services/api.ts`)

**Technology choice:** Native `fetch` wrapped in a typed client, rather than `axios`. This avoids an extra dependency while keeping the bundle lean for a PWA. If `axios` is later preferred (interceptors are simpler), it can be swapped without changing calling code because the client is fully abstracted behind a typed interface.

```typescript
// Error shape matching REQ-05 backend envelope
interface ApiError {
  code: string;
  message: string;
  detail?: unknown;
}

class ApiClient {
  private baseUrl: string;

  constructor(baseUrl: string) { this.baseUrl = baseUrl; }

  async get<T>(path: string, options?: RequestInit): Promise<T>
  async post<T>(path: string, body: unknown, options?: RequestInit): Promise<T>
  async put<T>(path: string, body: unknown, options?: RequestInit): Promise<T>
  async patch<T>(path: string, body: unknown, options?: RequestInit): Promise<T>
  async delete<T>(path: string, options?: RequestInit): Promise<T>

  // private: normalizeError(response: Response): Promise<never>
  //   parses {"error": {...}} and throws typed ApiError
}

export const apiClient = new ApiClient(import.meta.env.VITE_API_BASE_URL ?? '/api/v1');
```

The client reads `X-Request-ID` from responses and stores it for error reporting. It does not handle authentication (that is added in the auth spec via an interceptor-style wrapper).

### 3.5 Configuration (`src/config.ts`)

```typescript
export const config = {
  apiBaseUrl:    import.meta.env.VITE_API_BASE_URL    ?? '/api/v1',
  appName:       import.meta.env.VITE_APP_NAME        ?? 'CivicStein',
  appVersion:    import.meta.env.VITE_APP_VERSION     ?? '0.1.0',
  enableDevtools:import.meta.env.VITE_ENABLE_DEVTOOLS === 'true',
} as const;
```

### 3.6 App Shell (`App.tsx`)

The foundation `App.tsx` renders a minimal shell: app name, version, environment badge and a link to the API health endpoint. No routing library yet — React Router is added when the first routed feature (citizen reporting) is implemented.

---

## 4. Environment Variable Design

### Backend (`.env.example`)

```bash
# Copy to .env — never commit .env to version control
# Generate SECRET_KEY with: python -c "import secrets; print(secrets.token_hex(32))"

# Application
APP_NAME=CivicStein
APP_VERSION=0.1.0
APP_ENV=development          # development | staging | production
DEBUG=false

# Database — use postgresql+asyncpg:// scheme for the application.
# Obtain the exact hostname, username and port from your Supabase project's
# Connect dialog (Dashboard > Connect). Do not guess or construct these values.
#
# Option 1 — Direct connection (recommended for initial setup):
#   Host:  db.<project-ref>.supabase.co  Port: 5432
#   Use DB_POOL_SIZE=2 (default)
DATABASE_URL=postgresql+asyncpg://postgres.<project-ref>:password@db.<project-ref>.supabase.co:5432/postgres
#
# Option 2 — Session pooler (PgBouncer session mode):
#   Host:  aws-0-<region>.pooler.supabase.com  Port: 5432
#   Use DB_POOL_SIZE=2 (default); compatible with prepared statements
# DATABASE_URL=postgresql+asyncpg://postgres.<project-ref>:password@aws-0-<region>.pooler.supabase.com:5432/postgres
#
# Option 3 — Transaction pooler (PgBouncer transaction mode):
#   Host:  aws-0-<region>.pooler.supabase.com  Port: 6543
#   Use DB_POOL_SIZE=0 (activates NullPool + disables prepared statements)
# DATABASE_URL=postgresql+asyncpg://postgres.<project-ref>:password@aws-0-<region>.pooler.supabase.com:6543/postgres

# Database pool settings
# Set DB_POOL_SIZE=0 for transaction-mode pooler only; use 2 for direct/session connections
DB_POOL_SIZE=2
DB_MAX_OVERFLOW=3
DB_POOL_TIMEOUT=30
DB_POOL_RECYCLE=1800

# Database — use postgresql+psycopg:// scheme for Alembic migrations (Psycopg 3).
# Use the direct connection host (port 5432) — Alembic runs outside the app pool.
# Falls back to DATABASE_URL with +asyncpg replaced by +psycopg if not set.
ALEMBIC_DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:password@db.<project-ref>.supabase.co:5432/postgres

# Used by pytest only — a separate test schema or project to avoid touching production data
TEST_DATABASE_URL=postgresql+asyncpg://postgres.<project-ref>:password@db.<project-ref>.supabase.co:5432/postgres

# Supabase — obtain from project Dashboard > Settings > API
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_ANON_KEY=your-anon-key-here
SUPABASE_SERVICE_KEY=your-service-role-key-here   # never commit; never log
# SUPABASE_ANON_KEY and SUPABASE_SERVICE_KEY are optional at startup.
# The health endpoint starts without them; they are required only when Storage is used.

# Security — generate with: python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY=replace-with-generated-hex-string      # never commit; never log

# CORS — comma-separated list of allowed origins (merged with FRONTEND_ORIGIN)
FRONTEND_ORIGIN=http://localhost:5173
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:3000

# AI provider credentials — optional; not required for foundation startup.
# These are validated only when the AI pipeline module is loaded (future spec).
GROQ_API_KEY=
GEMINI_API_KEY=
```

### Frontend (`frontend/.env.example`)

```bash
# Copy to .env.local — never commit .env.local
# Only VITE_-prefixed variables are exposed to the browser build.
# Never put backend secrets, database URLs or service keys here.

# API base URL — points to backend in development; set to Render URL in production
VITE_API_BASE_URL=http://localhost:8000/api/v1

# App metadata
VITE_APP_NAME=CivicStein
VITE_APP_VERSION=0.1.0

# Developer experience
VITE_ENABLE_DEVTOOLS=false
```

---

## 5. GitHub CI Workflow Design

```yaml
# .github/workflows/ci.yml
on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main, develop]

jobs:
  backend:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: supabase/postgres:15.1.0.147   # includes PostGIS and pgvector
        env:
          POSTGRES_USER: test
          POSTGRES_PASSWORD: test
          POSTGRES_DB: civicstein_test
        ports: ["5432:5432"]
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    env:
      TEST_DATABASE_URL: postgresql+asyncpg://test:test@localhost:5432/civicstein_test
      ALEMBIC_DATABASE_URL: postgresql+psycopg://test:test@localhost:5432/civicstein_test
      APP_ENV: development
      SECRET_KEY: ci-test-secret-not-real
      SUPABASE_URL: http://localhost:54321
      SUPABASE_ANON_KEY: ci-placeholder
      SUPABASE_SERVICE_KEY: ci-placeholder
      DATABASE_URL: postgresql+asyncpg://test:test@localhost:5432/civicstein_test
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install -r requirements.txt
        working-directory: backend
      - run: pytest --tb=short --cov=app --cov-report=term-missing
        working-directory: backend

  frontend:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: "20" }
      - run: npm ci
        working-directory: frontend
      - run: npm run type-check
        working-directory: frontend
      - run: npm run lint
        working-directory: frontend
```

**CI PostgreSQL image note:** `supabase/postgres` is used to get PostGIS and pgvector in CI without manual extension installation. The foundation tests do not use PostGIS or pgvector columns yet, but using this image from the start means later specs don't need to change CI configuration.

---

## 6. Key Design Decisions and Trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| Standard library `logging` + JSON formatter over `structlog` | One fewer dependency; sufficient for Render log parsing | Slightly more boilerplate; `structlog` can be introduced later if needed |
| Native `fetch` over `axios` in frontend | Smaller bundle; no extra dep for a PWA | Interceptor pattern is slightly more verbose; swappable |
| Psycopg 3 (`psycopg[binary]`) for Alembic over psycopg2 | Actively maintained; native binary protocol; consistent with Psycopg 3 ecosystem | Requires `psycopg[binary]` in `requirements.txt`; slightly less ubiquitous than psycopg2 in older tutorials |
| Configurable DB pool with `DB_POOL_SIZE=0` for NullPool | Supabase transaction-mode session pooler requires NullPool; direct connections use pool_size=2 | Slightly more configuration surface; documented clearly in `.env.example` |
| Separate liveness (`/health`) and readiness (`/ready`) endpoints | Render (and Kubernetes) pattern: liveness confirms process is alive; readiness confirms it can serve traffic | Two endpoints instead of one; both are trivial to implement |
| `supabase/postgres` Docker image in CI | Gets PostGIS + pgvector without manual setup | Larger image; slightly slower CI spin-up |
| Empty initial Alembic migration | Confirms toolchain without locking in schema prematurely | Developers must remember to generate real migrations per feature |
| AI credentials optional at startup | Foundation must start without AI keys; AI pipeline is a separate spec | AI features silently unavailable if keys are absent; pipeline module validates keys on load |
| `ConfigurationError` on missing Supabase keys | Fails fast with a clear message rather than a cryptic import error | Storage module is not importable in environments without Supabase keys; tests that don't need storage must mock or skip it |
| `create_app()` factory function | Enables testability (create a fresh app per test) | Slight indirection; standard FastAPI pattern |
| `.kiro/` tracked by Git | Steering, specs and hooks are genuine project artifacts that must survive clones | `.gitignore` must not accidentally exclude `.kiro/`; verified in Task 1.2 |
| MIT License committed at root | Zero-cost constraint; all direct dependencies are MIT or Apache 2.0 compatible | License must be verified per dependency when new packages are added |

---

## 7. Security Design Notes

Grounded in `security.md`:

- `SUPABASE_SERVICE_KEY` and `SECRET_KEY` are excluded from `Settings.__repr__` and from `model_dump()`. Any future code that serializes settings for debugging must be audited against this.
- The `JsonFormatter` in `logging.py` has an explicit field blocklist (`password`, `token`, `secret`, `key`, `audio_path`, `location`). Fields matching this list are replaced with `"[REDACTED]"`.
- Storage paths are not designed yet (that is the evidence spec) but `storage.py` is scaffolded so future specs have a stable import path.
- `generate_secure_token(nbytes=32)` produces 32 bytes = 256 bits of entropy, satisfying the ≥256-bit requirement for guest tracking tokens.
- No authentication logic is introduced here; `security.py` contains only primitives to avoid circular imports when the auth module imports it.

---

## 8. Deferred Decisions

The following are explicitly deferred to their own specs:

- **JWT implementation** (`SECRET_KEY` is configured here but not used)
- **Argon2 PasswordHasher configuration** (time cost, memory cost) — `hash_password`/`verify_password` use `argon2-cffi` defaults here
- **pgvector and PostGIS column definitions** — `Base.metadata` has no tables yet
- **React Router setup** — added in the citizen reporting spec
- **shadcn component instantiation** — added per feature
- **Offline / service worker caching strategy** — `vite-plugin-pwa` is configured but caching rules are minimal
