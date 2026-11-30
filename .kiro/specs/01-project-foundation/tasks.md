# Specification 01 — Project Foundation: Tasks

## Instructions for Implementation

Work through tasks in the order listed. Each task references the requirements and design sections it implements. Complete and verify each task before beginning the next. Do not create files outside the paths specified. Do not implement authentication, complaints, AI or department workflows.

Mark each task `[x]` when complete and verified.

---

## Phase 1 — Repository Skeleton

### Task 1.1 — Create directory structure
**Implements:** Design §1, REQ-13.1 (.kiro tracking), REQ-13.6 (MIT License)
**Files to create:**
- `backend/app/__init__.py` (empty)
- `backend/app/core/__init__.py` (empty)
- `backend/app/integrations/__init__.py` (empty)
- `backend/app/modules/__init__.py` (empty)
- `backend/migrations/versions/` (directory)
- `backend/tests/__init__.py` (empty)
- `frontend/src/components/.gitkeep`
- `frontend/public/icons/.gitkeep`
- `knowledge/.gitkeep`
- `LICENSE` (MIT License text at workspace root, if not already present)

The `.kiro/` directory is already populated with steering and spec files, so it is implicitly tracked. No `.gitkeep` needed there, but Task 1.2 must confirm `.gitignore` does not exclude it.

**Verification:** `Get-ChildItem backend, frontend -Recurse` shows all directories present. `Test-Path LICENSE` returns True.

**Status: [x] COMPLETE** — All directories, `__init__.py` files, `.gitkeep` markers and LICENSE verified present (November 29, 2026).

---

### Task 1.2 — Verify and update `.gitignore`
**Implements:** REQ-13.1
**Action:** Read the existing `.gitignore`. Confirm:
1. `.env` and `.env.*` (excluding `.env.example`) are excluded.
2. `.kiro/` is **not** excluded — the steering, specs and hooks directories must remain tracked by Git.
3. Add an explicit comment near the top: `# .kiro/ is intentionally tracked — do not add it here`.

If any exclusion entry is missing, add it. Do not remove existing entries.

**Verification:** `git check-ignore -v backend/.env` returns a match. `git check-ignore -v backend/.env.example` returns no match. `git check-ignore -v .kiro/steering/product.md` returns no match (not ignored).

**Status: [x] COMPLETE** — All three git check-ignore verifications passed. `.gitignore` updated with explicit `.kiro/` tracking comment.

---

## Phase 2 — Backend Configuration and Core

### Task 2.1 — Backend `requirements.txt`
**Implements:** REQ-01.7, Design §2
**File:** `backend/requirements.txt`

Include pinned compatible versions:
```
# Web framework
fastapi==0.115.5
uvicorn[standard]==0.32.1

# Data validation and settings
pydantic==2.10.3
pydantic-settings==2.6.1

# Database — async (application) and sync (Alembic migrations)
sqlalchemy[asyncio]==2.0.36
asyncpg==0.30.0
psycopg[binary]==3.2.3        # Psycopg 3 for Alembic synchronous migrations
alembic==1.14.0

# Security
argon2-cffi==23.1.0

# Supabase client (Storage only)
supabase==2.10.0

# HTTP client (testing and future integrations)
httpx==0.28.0

# Testing
pytest==8.3.4
pytest-asyncio==0.24.0
pytest-cov==6.0.0
anyio[trio]==4.7.0            # required by pytest-asyncio
```

**Note:** `psycopg[binary]` (Psycopg 3) replaces `psycopg2-binary`. The `[binary]` extra bundles the compiled C extension. Verify availability with `pip index versions psycopg` before pinning. AI provider SDKs (`groq`, `google-generativeai`) are not included here — they are added in the AI pipeline spec.

**Verification:** `pip install -r requirements.txt` in a clean venv completes without conflicts.

---

### Task 2.2 — Core configuration module
**Implements:** REQ-02, Design §2.1
**File:** `backend/app/core/config.py`

- Define `Settings(BaseSettings)` with all fields listed in Design §2.1, including `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `GROQ_API_KEY` and `GEMINI_API_KEY`.
- `@field_validator("DATABASE_URL")` raises `ValueError` if scheme is not `postgresql+asyncpg://`.
- `@field_validator("ALLOWED_ORIGINS", mode="before")` parses comma-separated string to `list[str]`; in `development` mode, appends `http://localhost:5173` and `http://localhost:3000` if not present.
- Custom `__repr__` replaces `SUPABASE_SERVICE_KEY` and `SECRET_KEY` values with `"[REDACTED]"`.
- `get_settings()` decorated with `@lru_cache`.
- `model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=True)`.
- `GROQ_API_KEY` and `GEMINI_API_KEY` have default `""` and are not validated here.

**Verification:** `python -c "from app.core.config import get_settings; s = get_settings(); print(repr(s))"` runs without error and shows `[REDACTED]` for sensitive fields (with a `.env` present).

---

### Task 2.3 — Structured logging module
**Implements:** REQ-04, Design §2.3
**File:** `backend/app/core/logging.py`

- `JsonFormatter(logging.Formatter)` serializes records to JSON with `timestamp`, `level`, `logger`, `message`, `request_id`.
- `_REQUEST_ID_VAR: ContextVar[str]` initialized to `""`.
- `get_request_id() -> str` returns the current context var value.
- `set_request_id(value: str)` sets it.
- `setup_logging(level: str)` configures the root logger; replaces uvicorn's default handler with `JsonFormatter`.
- `RequestIDMiddleware(BaseHTTPMiddleware)`:
  - Generates `uuid4()` string per request.
  - Calls `set_request_id(request_id)`.
  - Appends `X-Request-ID` header to response.
  - Resets context var after response.
- Module-level comment listing blocked field names: `password`, `token`, `secret`, `key`, `audio_path`, `location`.

**Verification:** Start the app in dev mode; make a request; confirm the log line is valid JSON containing `request_id` and `X-Request-ID` appears in the response headers.

---

### Task 2.4 — Exception handling module
**Implements:** REQ-05, Design §2.4
**File:** `backend/app/core/exceptions.py`

- Define `AppError` base class and all subclasses listed in Design §2.4.
- Provide three handler functions (not registered here; registered in `main.py`):
  - `app_error_handler(request, exc) -> JSONResponse`
  - `validation_error_handler(request, exc) -> JSONResponse`
  - `unhandled_error_handler(request, exc) -> JSONResponse`

**Verification:** Import the module; instantiate `NotFoundError("test")` and confirm `status_code == 404`, `code == "NOT_FOUND"`.

---

### Task 2.5 — Database module
**Implements:** REQ-06, Design §2.5
**File:** `backend/app/core/database.py`

- Create async engine using `_make_engine(settings)` from Design §2.5: uses `NullPool` when `DB_POOL_SIZE == 0`, or configures pool from `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE` otherwise.
- Create `AsyncSessionLocal` using `async_sessionmaker`.
- Implement `get_db()` async generator.
- Define `Base(DeclarativeBase)`.
- Implement `check_database_connection(session: AsyncSession) -> bool` that runs `SELECT 1` with a five-second timeout and returns `False` on failure. The standard pool uses pre-ping and the engine hides SQL parameters. Use the Supabase Session pooler for initial development. Transaction pooler compatibility is unverified.

**Verification:** With a valid `DATABASE_URL`, `python -c "from app.core.database import Base; print(Base.metadata)"` runs without error.

---

### Task 2.6 — Security utilities module
**Implements:** REQ-13.3, Design §2.6
**File:** `backend/app/core/security.py`

- Implement `hash_password`, `verify_password`, `generate_secure_token`, `hash_token` as specified in Design §2.6.
- `verify_password` returns `False` for mismatched or malformed hashes. `generate_secure_token` requires at least 32 random bytes.
- Module docstring states: "SUPABASE_SERVICE_KEY and SECRET_KEY must never appear in logs, error responses or any client-facing output."

**Verification:** `python -c "from app.core.security import generate_secure_token, hash_token; t = generate_secure_token(); print(len(t), hash_token(t))"` — token length is 43 characters (32 bytes URL-safe base64), hash is 64-character hex string.

---

### Task 2.7 — Supabase storage integration
**Implements:** REQ-08, Design §2.7
**File:** `backend/app/integrations/storage.py`

- Module-level docstring with the architectural boundary statement from Design §2.7.
- Module-level `_client: Client | None = None`.
- `get_supabase_client() -> Client` — initializes on first call; raises `ConfigurationError` only if `SUPABASE_URL` or `SUPABASE_SERVICE_KEY` are absent **and the caller is actually requesting the client**. The module must be importable and the application must start without these credentials; the error is deferred to first use.
- `get_storage_client()` — returns `get_supabase_client().storage`. Intended for use by evidence upload and other Storage operations in future specs; never called by the health or readiness endpoints.
- Explicit comment: "SUPABASE_SERVICE_KEY is never logged or included in any response body."

**Verification:** With `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` unset, the module imports cleanly and the application starts (health endpoint returns 200). Calling `get_supabase_client()` raises `ConfigurationError` with a clear message only when explicitly invoked.

---

### Task 2.8 — FastAPI application entry point
**Implements:** REQ-01, REQ-03, REQ-05, Design §2.2, §2.8
**File:** `backend/app/main.py`

- `create_app() -> FastAPI`:
  - Calls `get_settings()`.
  - Calls `setup_logging(level)`.
  - Adds `CORSMiddleware` with `allow_origins=settings.allowed_origins_list`, `allow_credentials=True`, `allow_methods=["*"]`, `allow_headers=["*"]`.
  - Adds `RequestIDMiddleware`.
  - Registers `app_error_handler`, `validation_error_handler`, `unhandled_error_handler`.
  - Uses `@asynccontextmanager lifespan` for startup log and engine dispose on shutdown.
  - Registers `GET /` returning `{"message": "CivicStein API", "version": APP_VERSION}`.
  - Registers separate `GET /api/v1/health` (liveness — no DB) and `GET /api/v1/ready` (readiness — queries DB).

- `app = create_app()` at module level.

Liveness endpoint (never touches DB):
```python
@app.get("/api/v1/health")
async def health():
    return {"status": "ok", "version": settings.APP_VERSION, "env": settings.APP_ENV}
```

Readiness endpoint (queries DB):
```python
@app.get("/api/v1/ready")
async def ready(db: AsyncSession = Depends(get_db)):
    ok = await check_database_connection(db)
    if ok:
        return {"status": "ready", "database": "connected"}
    raise ServiceUnavailableError(message="Database unreachable", detail={"database": "unreachable"})
```

**Verification:** `uvicorn app.main:app --reload` starts; `curl localhost:8000/api/v1/health` returns `{"status":"ok",...}` (no DB needed); `curl localhost:8000/api/v1/ready` returns `{"status":"ready",...}` with a live DB, or `503` without one.

---

### Task 2.9 — Backend environment example file
**Implements:** REQ-02.5, REQ-13.2, Design §4
**File:** `backend/.env.example`

Use Design §4 as the starting point for `.env.example` and document the Session pooler recommendation, migration URL fallback, Windows variable precedence and production settings. Every variable must have a comment explaining its purpose and format. Include a warning comment at the top: "# Copy to .env — never commit .env to version control."

**Verification:** File contains all variables from `Settings`; `grep -c "never commit" backend/.env.example` returns at least 1.

---

### Task 2.10 — Alembic configuration
**Implements:** REQ-07, Design §2.9
**Files:**
- `backend/alembic.ini`
- `backend/migrations/env.py`
- `backend/migrations/script.py.mako` (standard Alembic template)
- `backend/migrations/versions/0001_initial.py`

`alembic.ini`: set `script_location = migrations`; set `sqlalchemy.url = placeholder://` (actual URL comes from env.py).

`migrations/env.py`:
- Imports `Settings` via `get_settings()`.
- Uses `ALEMBIC_DATABASE_URL` if set (must use `postgresql+psycopg://` scheme for Psycopg 3).
- Falls back to replacing `postgresql+asyncpg://` with `postgresql+psycopg://` in `DATABASE_URL`.
- Sets `target_metadata = Base.metadata`.
- Implements `run_migrations_online()` with a synchronous Psycopg 3 engine (`create_engine`).

`migrations/versions/0001_initial.py`:
```python
"""Initial empty migration

Revision ID: 0001
"""
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    pass

def downgrade() -> None:
    pass
```

**Verification:** From `backend/`, run `python -m alembic upgrade head --sql` with synthetic URLs. Test the explicit and fallback URLs with percent-encoded passwords. Online verification requires a separate database run.

---

### Task 2.11 — `pyproject.toml` for pytest
**Implements:** REQ-11.4, Design §5
**File:** `backend/pyproject.toml`

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
addopts = "--tb=short"

[tool.coverage.run]
source = ["app"]
omit = ["tests/*", "migrations/*"]
```

**Verification:** `pytest --co` from `backend/` exits zero and lists all test files.

---

## Phase 3 — Backend Tests

### Task 3.1 — Test configuration (`conftest.py`)
**Implements:** REQ-11.1, Design §5
**File:** `backend/tests/conftest.py`

- The session fixture overrides every application environment variable with test values and disables dotenv loading.
- The app fixture adds test-only routes. The HTTP client uses httpx ASGITransport and backend tests use mock sessions and database calls.
- The liveness test enters the application lifespan and checks that no database engine is requested.

**Verification:** Run the backend pytest suite from `backend/`.

---

### Task 3.2 — Health endpoint tests
**Implements:** REQ-11.2
**File:** `backend/tests/test_health.py`

```python
async def test_health_returns_200(client):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data

async def test_root_returns_200(client):
    response = await client.get("/")
    assert response.status_code == 200

async def test_request_id_header_present(client):
    response = await client.get("/api/v1/health")
    assert "x-request-id" in response.headers
```

**Verification:** `pytest tests/test_health.py -v` — all tests pass.

---

### Task 3.3 — Exception handling tests
**Implements:** REQ-11.3
**File:** `backend/tests/test_exceptions.py`

Add a test-only route in `conftest.py` that raises `NotFoundError` and another that raises a bare `Exception`, registered only on the test fixture app. Use `ASGITransport(app=app, raise_app_exceptions=False)` for the crash route so pytest can assert against the generated 500 response. Then:

```python
async def test_not_found_error_returns_404(client):
    response = await client.get("/test/not-found")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert "message" in body["error"]

async def test_unhandled_exception_returns_500_without_traceback(client):
    response = await client.get("/test/crash")
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "Traceback" not in response.text
```

**Verification:** `pytest tests/test_exceptions.py -v` — all tests pass.

---

### Phase 2 and Phase 3 verification after the Codex review fixes

- Python 3.10.11 in the existing backend virtual environment ran `python -m pytest -v` with 111 passing tests and zero failures. `python -m pytest --cov=app --cov-report=term-missing` also passed with 93% application coverage.
- Application lifespan and liveness passed with synthetic settings and without database or Storage access. Readiness success, failure and timeout were exercised with mocks.
- `python -m alembic upgrade head --sql` generated SQL through revision `0001` with explicit and fallback URLs containing percent-encoded synthetic passwords.
- Phase 2 implementation and Phase 3 isolated test verification are ready for review. Online migration and real PostgreSQL integration checks remain open. No live Supabase connection was used, and transaction pooler compatibility remains unverified.

---

## Phase 4 — Frontend

### Task 4.1 — Initialize Vite + React + TypeScript
**Implements:** REQ-09.1, Design §3.1
**Action:** Run `npm create vite@latest . -- --template react-ts` from `frontend/`. Accept overwrite if prompted. Confirm `package.json` has `"type": "module"`.

**Verification:** `npm run dev` starts the dev server without errors.

---

### Task 4.2 — Configure TypeScript strict mode
**Implements:** REQ-09.4, Design §3.1
**File:** `frontend/tsconfig.json`

Ensure: `"strict": true`, `"noUnusedLocals": true`, `"noUnusedParameters": true`. Add path alias: `"paths": { "@/*": ["./src/*"] }`.

**File:** `frontend/tsconfig.node.json` — add same strict options.

**Verification:** `npm run type-check` exits zero on the clean template.

---

### Task 4.3 — Install and configure Tailwind CSS
**Implements:** REQ-09.2, Design §3.2
**Action:** `npm install -D tailwindcss postcss autoprefixer && npx tailwindcss init -p --ts`
**Files to update:**
- `frontend/tailwind.config.ts`: set `content: ["./index.html", "./src/**/*.{ts,tsx}"]`.
- `frontend/src/index.css`: add `@tailwind base; @tailwind components; @tailwind utilities;`.
- `frontend/src/main.tsx`: import `./index.css`.

**Verification:** `npm run build` exits zero; `dist/` contains CSS with Tailwind utilities.

---

### Task 4.4 — Initialize shadcn/ui
**Implements:** REQ-09.2, Design §3.2
**Action:** `npx shadcn@latest init` — choose default style (New York or Default, record choice), CSS variables enabled, Tailwind configured.
**Files created:** `frontend/components.json`, updates to `tailwind.config.ts` and `src/index.css`.

Do not add any shadcn components yet; just the base configuration.

**Verification:** `components.json` exists; `npm run build` still exits zero.

---

### Task 4.5 — Configure vite-plugin-pwa
**Implements:** REQ-09.3, Design §3.3
**Action:** `npm install -D vite-plugin-pwa`
**File:** `frontend/vite.config.ts` — add `VitePWA` plugin with manifest from Design §3.3.
**File:** `frontend/public/icons/icon-192.png` and `icon-512.png` — create placeholder 1x1 PNGs (can use a script or a committed placeholder; must exist so the manifest does not 404).

**Verification:** `npm run build` exits zero; `dist/manifest.webmanifest` or `dist/manifest.json` is present and valid JSON.

---

### Task 4.6 — Configure ESLint
**Implements:** REQ-09.5, Design §3.1
**Action:** Vite's template includes basic ESLint. Extend with `@typescript-eslint/recommended` and `plugin:react-hooks/recommended` if not already present.
**File:** `frontend/eslint.config.js` (or `.eslintrc.cjs` if the template uses the legacy format).
**Script:** Confirm `package.json` has `"lint": "eslint . --ext ts,tsx --report-unused-disable-directives --max-warnings 0"`.

**Verification:** `npm run lint` exits zero on the clean project.

---

### Task 4.7 — Configure `type-check` script
**Implements:** REQ-09.6
**File:** `frontend/package.json`
Add: `"type-check": "tsc --noEmit"`.

**Verification:** `npm run type-check` exits zero.

---

### Task 4.8 — Configure Vite dev server proxy and base URL
**Implements:** REQ-09.7, REQ-09.9, Design §3.1
**File:** `frontend/vite.config.ts`

Add to `defineConfig`:
```typescript
server: {
  proxy: {
    '/api': {
      target: 'http://localhost:8000',
      changeOrigin: true,
    },
  },
},
build: {
  outDir: 'dist',
},
base: process.env.VITE_BASE_URL ?? '/',
```

**Verification:** `npm run dev` starts; requests to `/api/v1/health` from the browser are proxied to the backend.

---

### Task 4.9 — Implement `src/config.ts`
**Implements:** REQ-10.3, Design §3.5
**File:** `frontend/src/config.ts`

Implement the typed `config` object from Design §3.5.

**Verification:** `npm run type-check` exits zero; `config.appName` is `"CivicStein"` by default.

---

### Task 4.10 — Implement `src/services/api.ts`
**Implements:** REQ-09.8, Design §3.4
**File:** `frontend/src/services/api.ts`

Implement `ApiClient` class and `apiClient` singleton from Design §3.4. Ensure:
- All methods are typed with generic `<T>`.
- `normalizeError` parses `{"error": {...}}` envelope.
- `X-Request-ID` from responses is stored and accessible via `apiClient.lastRequestId`.

**Verification:** `npm run type-check` exits zero; no TypeScript errors.

---

### Task 4.11 — App shell (`App.tsx`)
**Implements:** REQ-09, Design §3.6
**File:** `frontend/src/App.tsx`

Replace Vite's default template with:
- Display `config.appName` and `config.appVersion`.
- Display current `APP_ENV` (read from `config` if exposed, otherwise omit).
- A single `<a>` link to `/api/v1/health` for quick validation.
- Use at least one Tailwind utility class to confirm the CSS pipeline works.

**Verification:** `npm run build` exits zero; opening `dist/index.html` via a static server shows the app name and link.

---

### Task 4.12 — Frontend environment example file
**Implements:** REQ-10.1, REQ-10.2, Design §4
**File:** `frontend/.env.example`

Create from Design §4 (updated). Variables: `VITE_API_BASE_URL`, `VITE_APP_NAME`, `VITE_APP_VERSION`, `VITE_ENABLE_DEVTOOLS`. No `VITE_MAPBOX_TOKEN` — OpenStreetMap requires no token and none is scaffolded at this stage. Top comment: "# Copy to .env.local — never commit secrets. Never put backend keys or database URLs here."

**Verification:** File contains all `VITE_`-prefixed variables documented in Design §4. No backend secrets or database URLs present.

---

## Phase 5 — Infrastructure and Documentation

### Task 5.1 — Backend Dockerfile
**Implements:** Design §2.10
**File:** `backend/Dockerfile`

Use the Dockerfile from Design §2.10. Use `python:3.11.9-slim` (pinned patch version). CMD uses `${PORT:-8000}`.

**Verification:** `docker build -t civicstein-api backend/` completes without errors. Image is based on `python:3.11.9-slim`.

---

### Task 5.2 — `render.yaml`
**Implements:** Design §2.11
**File:** `render.yaml` (at workspace root)

Use the render.yaml from Design §2.11. Do not include real credentials or connection strings.

**Verification:** File is valid YAML; `python -c "import yaml; yaml.safe_load(open('render.yaml'))"` exits zero.

---

### Task 5.3 — GitHub CI workflow
**Implements:** REQ-12, Design §5
**File:** `.github/workflows/ci.yml`

Use the workflow from Design §5. Confirm:
- Both jobs (`backend`, `frontend`) are present.
- The PostgreSQL service uses `supabase/postgres`.
- No real secrets are hardcoded.

**Verification:** Push to a `develop` branch; the Actions tab shows both jobs queued. (If GitHub Actions is not available, verify the YAML is parseable: `python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"` exits zero.)

---

### Task 5.4 — `docs/ENVIRONMENT.md`
**Implements:** REQ-13.2, Design §4
**File:** `docs/ENVIRONMENT.md`

Document every environment variable from both `.env.example` files in a single reference table with columns: Variable, Required, Default, Description, How to obtain.

Include sections:
- Backend variables
- Frontend variables
- CI/CD variables
- Pre-commit secret scanning recommendation (`git-secrets` or `gitleaks`)
- Warning: never commit `.env` files

**Verification:** File exists; covers all variables from both `.env.example` files.

---

### Task 5.5 — Final integration verification
**Implements:** All requirements
**Actions (in order):**

1. `cd backend && pytest --tb=short -v` — all tests pass, no warnings about missing fixtures.
2. `cd backend && pytest --co` — zero collection errors.
3. `cd frontend && npm run type-check` — exits zero.
4. `cd frontend && npm run lint` — exits zero.
5. `cd frontend && npm run build` — exits zero; `dist/` is populated.
6. Start backend: `cd backend && uvicorn app.main:app --reload`.
7. Start frontend dev server: `cd frontend && npm run dev`.
8. `curl http://localhost:8000/api/v1/health` — returns `{"status":"ok",...}`.
9. Browser `http://localhost:5173` — app shell renders with app name visible.
10. Browser `http://localhost:5173/api/v1/health` — proxied request returns health JSON (confirms CORS + proxy config).

**Record results** in a brief note appended to this file once complete.

---

## Completion Checklist

Before marking this spec complete, confirm:

- [ ] All 13 requirements have at least one passing test or manual verification step documented
- [x] `backend/tests/` has at least 5 passing tests
- [ ] `npm run type-check` and `npm run lint` both exit zero
- [ ] `npm run build` exits zero
- [ ] No secrets appear in any committed file
- [ ] `.env.example` files are committed; `.env` files are not
- [ ] `docs/ENVIRONMENT.md` covers all variables
- [ ] `alembic upgrade head` runs cleanly against a Supabase connection
- [ ] CI workflow YAML is committed and valid
- [ ] `render.yaml` is committed and valid
