# Deploying CivicStein (Render free tier + existing Supabase)

CivicStein is a simulated municipal workflow for demonstration. Deploy it only with synthetic data.

## Architecture

| Piece | Service | Notes |
|---|---|---|
| API + in-process durable worker | Render **web service**, native Python 3.11 runtime, free plan | One uvicorn process (`--workers 1`) so only one embedding model is in memory |
| Frontend PWA | Render **static site** | Rewrites `/api/*` to the API (same-origin proxy) and `/*` to `/index.html` |
| Database | Existing Supabase project, **Session pooler** URL, revision `0009` | Do not create a new database or reset it |
| Evidence | Supabase Storage bucket `complaint-evidence` (private) | Browsers get 5-minute signed URLs only |
| AI | Groq (Whisper, `openai/gpt-oss-20b`), Gemini (`gemini-3.5-flash-lite`), local MiniLM (fastembed ONNX) | Free tiers; failures degrade, never block submission |

The native runtime is used (not Docker) because a Render Docker service with `rootDir: backend` cannot read the
repository-level `knowledge/` folder, which holds `sources.json` and `graph/` needed at runtime. The native
runtime clones the whole repository, and `app/knowledge/sources.py` resolves `knowledge/` from the repository root.
`backend/Dockerfile` remains as an alternative and must be built from the repository root.

## Environment variables (civicstein-api)

Enter secrets in the dashboard; `render.yaml` marks them `sync: false`. Never commit values.

Required:

| Name | Value |
|---|---|
| `APP_ENV` | `production` (set by `render.yaml`) |
| `DEBUG` | `false` (set) |
| `DATABASE_URL` (secret) | Supabase **Session pooler** URL, `postgresql+asyncpg://postgres.<ref>:<encoded-password>@<pooler-host>:5432/postgres` |
| `SECRET_KEY` (secret) | `python -c "import secrets; print(secrets.token_urlsafe(48))"` (generate locally; production rejects weak keys) |
| `FRONTEND_ORIGIN` (secret slot) | `https://<static-site>.onrender.com` (HTTPS only; production rejects http and `*`) |
| `COOKIE_SECURE` | `true` (set) |
| `COOKIE_SAMESITE` | `lax` (set; correct because of the same-origin proxy) |
| `SUPABASE_URL` (secret slot) | `https://<ref>.supabase.co` |
| `SUPABASE_SERVICE_KEY` (secret) | Supabase service-role key (server only) |
| `GROQ_API_KEY` (secret) | Groq key (speech, classification, reasoning) |
| `GEMINI_API_KEY` (secret) | Gemini key (image analysis) |

Optional (defaults shown; full table in `docs/ENVIRONMENT.md`):

| Name | Default | Purpose |
|---|---|---|
| `ALEMBIC_DATABASE_URL` (secret) | empty | Only for running migrations; leave empty on Render if migrations run locally |
| `ALLOWED_ORIGINS` | empty | Extra HTTPS origins, comma-separated |
| `LOG_LEVEL` | `INFO` | |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT` / `DB_POOL_RECYCLE` | 2 / 3 / 30 / 1800 | Bounded pool for the free Supabase pooler |
| `EVIDENCE_BUCKET` | `complaint-evidence` | Private bucket; created private on first use if missing |
| `SIGNED_URL_TTL_SECONDS` | 300 | |
| `WORKER_ENABLED` / `WORKER_POLL_SECONDS` / `JOB_LEASE_SECONDS` / `JOB_MAX_ATTEMPTS` | true / 3.0 / 300 / 3 | In-process durable job worker |
| `AI_PROVIDER_TIMEOUT_SECONDS` / `INTELLIGENCE_LLM_TIMEOUT_SECONDS` | 30 / 45 | Provider timeouts |
| `GROQ_TRANSCRIPTION_MODEL` / `GROQ_TEXT_MODEL` / `GROQ_REASONING_MODEL` / `GEMINI_VISION_MODEL` | whisper-large-v3 / openai/gpt-oss-20b / openai/gpt-oss-20b / gemini-3.5-flash-lite | |
| `EMBEDDING_BACKEND` / `EMBEDDING_MODEL` / `EMBEDDING_CACHE_DIR` | fastembed / sentence-transformers/all-MiniLM-L6-v2 / `.cache/fastembed` | The build step downloads the model into the cache directory |
| `KNOWLEDGE_DIR` | empty (repository `knowledge/`) | Set only for Docker (`/app/knowledge`) |
| Rate limits, correlation, knowledge, priority and SLA settings | see `docs/ENVIRONMENT.md` | Defaults are the evaluated values |

Static site (`civicstein-web`): `VITE_API_BASE_URL=/api/v1` (set by `render.yaml`; keeps the API same-origin).

## Dashboard steps (deployment order)

1. **Database (no changes expected).** Locally, from `backend/`: `python -m alembic current` must print `0009 (head)`. Do not run downgrade or reset. Optional read-only check: `python -m scripts.live_readonly_check`.
2. **Create the Blueprint.** Render Dashboard > New > Blueprint > select the GitHub repository and branch `main`. Render reads `render.yaml` and proposes `civicstein-api` and `civicstein-web`.
3. **Enter API secrets** when prompted: `DATABASE_URL`, `SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`. Leave `ALEMBIC_DATABASE_URL` empty unless migrations will run on Render. For `FRONTEND_ORIGIN`, enter the static-site URL Render shows for `civicstein-web` (for example `https://civicstein-web.onrender.com`; if the name is taken Render appends a suffix, so copy the exact URL).
4. **Deploy `civicstein-api` first.** Build: `pip install -r requirements.txt && python -m scripts.prefetch_embedding_model` (about 2 to 4 minutes; the model download is part of it). Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers --forwarded-allow-ips='*'`. Health check `/api/v1/health`. Note the service URL, for example `https://civicstein-api.onrender.com`.
5. **Fix the API rewrite.** civicstein-web > Redirects/Rewrites: change the `/api/*` rule destination from `https://YOUR-CIVICSTEIN-API.onrender.com/api/*` to `https://<real-api-host>/api/*`. Keep it above the `/*` to `/index.html` rule. Also update the destination in `render.yaml` in a follow-up commit so a future Blueprint sync does not restore the placeholder.
6. **Deploy `civicstein-web`.** Build `npm ci && npm run build`, publish directory `dist`.
7. **If the static URL differs from `FRONTEND_ORIGIN`,** correct `FRONTEND_ORIGIN` on the API and redeploy the API. Requests from any other origin are rejected for cookie-authenticated endpoints.
8. **Create the first administrator** (if none exists in this database) locally, never on a shared machine: `python -m scripts.bootstrap_admin --email <admin-email>` (prompts for a hidden password).
9. Run the smoke tests below.

## Production smoke tests

Use the public URLs, a private browser window and synthetic data only.

1. `GET https://<api>/api/v1/health` returns `{"status":"ok"}` and `GET https://<web>/api/v1/ready` returns `ready` (through the proxy; this checks the rewrite and the database).
2. Open `https://<web>/`, `/map`, `/login`, `/official/login`, `/admin/login`, and reload `/official/incidents` directly: every route must load the app (SPA rewrite), not a 404.
3. `/map`: OpenStreetMap tiles and attribution appear; category and status filters change the list.
4. Register a citizen, sign out and sign in: the refresh cookie must survive a page reload (proves the proxy forwards `Set-Cookie` and `COOKIE_SECURE`/`SameSite` work).
5. Submit a clearly labelled synthetic report with the live camera, microphone and GPS (permissions require HTTPS, which Render provides). The ticket appears immediately; AI status moves from queued to complete within a minute or two once the instance is awake.
6. Sign in as a synthetic official and supervisor (see "Judge access") and open an incident, its intelligence tabs and repair plan; upload one repair photo (multipart through the proxy) and open it with "View" (signed URL).
7. In browser developer tools > Application > Service Workers, confirm the worker is active and that `/api/` requests are not served from cache (`NetworkOnly`).
8. Check Render logs: no tracebacks, no secrets, the worker started, and the first semantic search did not download a model.

Record the actual results; do not report the deployment as working until these pass on the public URLs.

## Public sandbox access

1. Confirm that the backend database and private evidence storage contain only synthetic demonstration data. Keep the public sandbox disabled anywhere that holds real data.
2. Run `python -m alembic upgrade head` from `backend/` against the intended database. Revision `0010` adds the session marker and leaves existing sessions as normal sessions.
3. Deploy the API with `PUBLIC_SANDBOX_ENABLED=true` in the Render API environment, then deploy the frontend. No frontend variables or demo credentials are required.
4. Open `/demo` and select **Launch Demo**. The five pre-existing synthetic accounts retain their role and department scopes. The session expires within one hour. **Switch demo role** returns to the cards and a successful launch revokes the previous browser session.
5. The dashboard is read-only for every public sandbox role. Use the normal portals for authorized manual access. To disable public access and invalidate existing sandbox sessions, set `PUBLIC_SANDBOX_ENABLED=false` and restart the API.

## Free-tier behaviour

- **Cold starts:** the free web service sleeps after about 15 minutes without traffic. The first request then waits for startup: about 10 s for the app, plus about 10 to 40 s to load the embedding model when a job or search needs it. The frontend shows "It may be starting up after a pause" for gateway and network errors. Keep-alive pings are deliberately not used.
- **Background jobs** run only while the instance is awake. Leases make interrupted jobs claimable again after restart; retries are bounded (`JOB_MAX_ATTEMPTS`, exponential backoff from 30 s). SLA indicators are computed on request; nothing is processed or escalated while the backend sleeps, so SLA processing is not guaranteed.
- **Groq/Gemini limits:** rate-limited or failing calls are retried with backoff; after the last attempt the result is stored as `provider_failed` and the UI explains why. Complaint submission never waits for AI.
- **Database blips:** `/api/v1/ready` returns 503 and the UI shows a temporary-unavailability message; the pool uses `pool_pre_ping`.
- **Memory:** measured locally on Python 3.11.15 (Windows): app ready at about 112 MB, graph loaded at 114 MB, model loaded and one hybrid search at about 303 MB peak. The 512 MB free instance leaves about 200 MB headroom for request handling, image validation (Pillow, 8 MB photo limit, 40-megapixel cap) and password hashing (Argon2 uses 64 MiB per login or registration, so several simultaneous sign-ins are the largest short-lived cost). This has not yet been measured on Render; watch the Metrics tab after deployment.
- **Disk is ephemeral:** the model downloaded during the build is part of the deploy; nothing written at runtime survives a restart (evidence goes to Supabase Storage).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| API fails at startup with a configuration error | Missing or weak `SECRET_KEY`, `http://` or `*` in `FRONTEND_ORIGIN`/`ALLOWED_ORIGINS`, or `DEBUG=true`. Fix the variable; the error names the rule, not the value |
| Login works but a reload signs you out | The `/api/*` rewrite still points to the placeholder or another host, or `FRONTEND_ORIGIN` does not match the static-site URL exactly |
| `403 ORIGIN_NOT_ALLOWED` on refresh | `FRONTEND_ORIGIN` mismatch (scheme, host or trailing slash) |
| `/ready` 503 | Wrong pooler URL or password encoding; use the Session pooler URL with a percent-encoded password |
| Evidence upload 503 | `SUPABASE_URL` or `SUPABASE_SERVICE_KEY` missing; the bucket must be private |
| Intelligence graph empty | `knowledge/graph` not present in the deploy (Docker built from `backend/` instead of the repository root, or `KNOWLEDGE_DIR` wrong) |
| First search very slow or "model unavailable" | The build step did not cache the model; check the build log for `model ... cached` |
| Instance restarts with out-of-memory | Reduce `DB_MAX_OVERFLOW`; keep `--workers 1`; avoid concurrent large uploads during demos |

## Rollback

- **Code:** Render Dashboard > service > Events or Deploys > select the last good deploy > "Rollback to this deploy" (no rebuild). Or revert the commit on GitHub and let auto-deploy run.
- **Configuration:** restore the previous environment variable values in the dashboard and redeploy.
- **Database:** no migration is part of this release (the database stays at `0009`). Do not downgrade: migration downgrades refuse to run while repair plans, closed incidents or intelligence jobs exist, and they never delete data.
- **Secrets exposure:** rotate the affected key at its provider (Supabase, Groq, Gemini), update the dashboard value and redeploy; rotate `SECRET_KEY` to invalidate all sessions.
