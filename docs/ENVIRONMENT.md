# CivicStein environment variables

Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env.local`.
Never commit either copy. All values below are placeholders.

## Backend (`backend/.env`)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `APP_ENV` | no | `development` | `development`, `staging` or `production`. Production enforces strong secrets, HTTPS origins and Secure cookies. |
| `DEBUG` | no | `false` | Must be `false` in production. |
| `DATABASE_URL` | yes | – | `postgresql+asyncpg://` URL. Use the Supabase **Session pooler** host from the Connect dialog (the direct host is IPv6-only). |
| `ALEMBIC_DATABASE_URL` | no | derived | `postgresql+psycopg://` URL for migrations. Falls back to `DATABASE_URL` with the driver swapped. |
| `TEST_DATABASE_URL` | no | empty | Reserved for opt-in database tests. The default suite uses in-memory SQLite. |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` | no | 2 / 3 / 30 / 1800 | Pool sizing for the free tier. |
| `SECRET_KEY` | yes | – | Signs access tokens and keys rate-limit counters. Generate with `python -c "import secrets; print(secrets.token_hex(32))"`. |
| `FRONTEND_ORIGIN` / `ALLOWED_ORIGINS` | no | `http://localhost:5173` | CORS and Origin allow-list. Never `*`. |
| `SUPABASE_URL` / `SUPABASE_ANON_KEY` / `SUPABASE_SERVICE_KEY` | no | empty | Storage only (later specs). The service key stays server-side. |
| `GROQ_API_KEY` / `GEMINI_API_KEY` | no | empty | AI providers (later specs). |
| `ACCESS_TOKEN_TTL_SECONDS` | no | 900 | Access token lifetime (15 min). |
| `REFRESH_TOKEN_TTL_SECONDS` | no | 604800 | Rolling refresh lifetime (7 days). |
| `SESSION_ABSOLUTE_TTL_SECONDS` | no | 2592000 | Absolute session cap (30 days). |
| `ACTIVATION_TOKEN_TTL_SECONDS` | no | 172800 | Staff activation link lifetime (48 h). |
| `COOKIE_SECURE` / `COOKIE_SAMESITE` | no | env default | Development: not Secure, `lax`. Otherwise Secure, `none`. Set `lax` in production when the frontend proxies `/api`. |
| `LOGIN_MAX_ATTEMPTS_PER_EMAIL_IP` / `LOGIN_MAX_ATTEMPTS_PER_IP` / `LOGIN_WINDOW_SECONDS` | no | 5 / 20 / 900 | Login throttling (PostgreSQL counters, no Redis). |
| `REGISTRATION_MAX_PER_IP` / `REGISTRATION_WINDOW_SECONDS` | no | 10 / 3600 | Registration throttling. |
| `EVIDENCE_BUCKET` | no | `complaint-evidence` | Private Supabase Storage bucket. Created private on first use and refused if it is public. Needs `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`. |
| `SIGNED_URL_TTL_SECONDS` | no | 300 | Evidence signed-URL lifetime (max 300). |
| `GUEST_REPORTS_MAX_PER_IP` / `GUEST_REPORTS_WINDOW_SECONDS` | no | 10 / 3600 | Guest submission throttle. |
| `WORKER_ENABLED` | no | `true` | Run the in-process job worker. Set `false` for tests or to pause AI processing. |
| `WORKER_POLL_SECONDS` / `JOB_LEASE_SECONDS` / `JOB_MAX_ATTEMPTS` | no | 3 / 300 / 3 | Worker poll interval, job lease and bounded retries. |
| `AI_PROVIDER_TIMEOUT_SECONDS` | no | 30 | Timeout for every Groq and Gemini call. |
| `GROQ_TRANSCRIPTION_MODEL` / `GROQ_TEXT_MODEL` / `GEMINI_VISION_MODEL` | no | `whisper-large-v3` / `openai/gpt-oss-20b` / `gemini-3.5-flash-lite` | Models, checked against the providers' model lists on 2026-12-03. `gemini-2.5-flash-lite` is listed but returns 404 for new projects. |
| `EMBEDDING_BACKEND` | no | `fastembed` | Local embeddings: `fastembed` (ONNX, CPU) or `sentence-transformers` (install separately). `fake` is for tests only. |
| `EMBEDDING_MODEL` / `EMBEDDING_CACHE_DIR` | no | `sentence-transformers/all-MiniLM-L6-v2` / `.cache/fastembed` | 384-dimension model, downloaded on first use into the cache directory. |
| `CORRELATION_RADIUS_M` / `CORRELATION_WINDOW_HOURS` | no | 100 / 336 | Search radius in metres and time window in hours (14 days). |
| `CORRELATION_W_SPATIAL` / `_DEPENDENCY` / `_SEMANTIC` / `_TEMPORAL` / `_HISTORY` | no | 0.30 / 0.30 / 0.25 / 0.10 / 0.05 | Component weights. Missing history is excluded from the denominator. Other missing signals count as 0. |
| `CORRELATION_RECORD_THRESHOLD` / `CORRELATION_PROPOSAL_THRESHOLD` / `CORRELATION_MIN_DEPENDENCY` / `CORRELATION_AUTO_THRESHOLD` | no | 0.30 / 0.55 / 0.40 / 0.80 | Store, propose and auto-group thresholds. Auto-grouping also requires the same category, spatial ≥ 0.60, semantic ≥ 0.60 and temporal ≥ 0.50 (each present). When semantic is missing, a pair is only proposed if spatial > 0, dependency ≥ the minimum and temporal > 0, and is never auto-grouped. |
| `CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE` / `CORRELATION_AUTO_MIN_CATEGORY_MARGIN` | no | 0.70 / 0.20 | Auto-grouping category gate. The shared category must be each complaint's top AI category (keyword-only matches never qualify), with at least this confidence and this margin over the second AI candidate (a single candidate's margin is its confidence). Failed criteria are stored in the candidate's `_meta.auto_blockers`. |
| `REPROCESS_MAX_PER_HOUR` | no | 20 | Hourly limit on staff AI reprocess requests, applied per complaint and per staff user. |
| `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` | no | – | Read only by `scripts/bootstrap_admin.py`. Prefer the hidden prompt. |

Argon2 uses the `argon2-cffi` defaults (64 MiB memory, time cost 3), which fit Render's free instance.

**Windows note:** operating-system environment variables override `.env`. If an old `GROQ_API_KEY`, `GEMINI_API_KEY` or `DATABASE_URL` is set system-wide, it wins, and AI calls fail with `provider_auth`. Reports are still accepted and reach `awaiting_review`, with AI shown as unavailable. To use the `.env` keys in a terminal, clear the stale values before starting the API (PowerShell: `$env:GROQ_API_KEY=$null; $env:GEMINI_API_KEY=$null`), or remove the stale user-level variables.

## Frontend (`frontend/.env.local`)

| Variable | Default | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | `/api/v1` | API base path. Keep the default when `/api` is proxied (Vite locally, Render rewrite in production). |

Only `VITE_` variables reach the browser bundle. Never put secrets there.

## Secret hygiene

- `.env` files are git-ignored; only `.env.example` placeholders are committed.
- Consider a local pre-commit secret scanner such as `gitleaks`.