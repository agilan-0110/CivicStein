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