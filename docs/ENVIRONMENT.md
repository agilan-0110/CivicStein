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
| `EMBEDDING_MODEL` / `EMBEDDING_CACHE_DIR` | no | `sentence-transformers/all-MiniLM-L6-v2` / `.cache/fastembed` | 384-dimension model, downloaded on first use into the cache directory. On Render the build runs `python -m scripts.prefetch_embedding_model` so cold starts do not download it. See `docs/DEPLOYMENT.md` for production values. |
| `CORRELATION_RADIUS_M` / `CORRELATION_WINDOW_HOURS` | no | 100 / 336 | Search radius in metres and time window in hours (14 days). |
| `CORRELATION_W_SPATIAL` / `_DEPENDENCY` / `_SEMANTIC` / `_TEMPORAL` / `_HISTORY` | no | 0.30 / 0.30 / 0.25 / 0.10 / 0.05 | Component weights. Missing history is excluded from the denominator. Other missing signals count as 0. |
| `CORRELATION_RECORD_THRESHOLD` / `CORRELATION_PROPOSAL_THRESHOLD` / `CORRELATION_MIN_DEPENDENCY` / `CORRELATION_AUTO_THRESHOLD` | no | 0.30 / 0.55 / 0.40 / 0.80 | Store, propose and auto-group thresholds. Auto-grouping also requires the same category, spatial ≥ 0.60, semantic ≥ 0.60 and temporal ≥ 0.50 (each present). When semantic is missing, a pair is only proposed if spatial > 0, dependency ≥ the minimum and temporal > 0, and is never auto-grouped. |
| `CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE` / `CORRELATION_AUTO_MIN_CATEGORY_MARGIN` | no | 0.70 / 0.20 | Auto-grouping category gate. The shared category must be each complaint's top AI category (keyword-only matches never qualify), with at least this confidence and this margin over the second AI candidate (a single candidate's margin is its confidence). Failed criteria are stored in the candidate's `_meta.auto_blockers`. |
| `REPROCESS_MAX_PER_HOUR` | no | 20 | Hourly limit on staff AI reprocess requests, applied per complaint and per staff user. |
| `KNOWLEDGE_DIR` | no | empty | Knowledge folder (`sources.json`, `documents/`, `graph/`). Empty means the repository `knowledge/` folder. |
| `KNOWLEDGE_VECTOR_K` / `KNOWLEDGE_KEYWORD_K` / `KNOWLEDGE_RRF_K` | no | 12 / 12 / 60 | Vector and full-text candidates per query, and the Reciprocal Rank Fusion constant. |
| `KNOWLEDGE_RESULT_LIMIT` | no | 6 | Default number of retrieved chunks (1 to 8). |
| `KNOWLEDGE_MIN_VECTOR_SIMILARITY` / `KNOWLEDGE_MIN_KEYWORD_TERMS` | no | 0.35 / 2 | Relevance gates. A chunk that meets neither is dropped; with no chunk left, retrieval returns `insufficient_evidence`. Fixed before evaluation, not tuned on it. |
| `KNOWLEDGE_EVIDENCE_MIN_SIMILARITY` / `KNOWLEDGE_EVIDENCE_MIN_KEYWORD_TERMS` / `KNOWLEDGE_EVIDENCE_MIN_KEYWORD_COVERAGE` | no | 0.5 / 3 / 0.5 | Spec 12 usable-evidence gate applied after the candidate gates: a chunk is used as evidence only if its vector similarity is at least 0.5, or it matches at least 3 distinct query terms (fewer when the query is shorter) covering at least half of them. Lets unrelated queries return `insufficient_evidence`. These defaults were chosen after inspecting the existing evaluation queries, so the evaluation of this gate is not independent. |
| `KNOWLEDGE_DOMAIN_BOOST` | no | 1.2 | Fused-score multiplier for chunks in the requested domains or `cross_infrastructure`. Other domains stay eligible. |
| `KNOWLEDGE_CHUNK_TARGET_TOKENS` / `KNOWLEDGE_CHUNK_OVERLAP_TOKENS` / `KNOWLEDGE_CHUNK_MAX_TOKENS` | no | 200 / 35 / 254 | Chunk size in MiniLM tokens, excluding special tokens. Max is at most 254 so content plus `[CLS]`/`[SEP]` fits the 256-token limit without silent truncation. |
| `KNOWLEDGE_MIN_CHARS_PER_PAGE` | no | 200 | Average extracted characters per page below which a document is `no_extractable_text`. |
| `KNOWLEDGE_EMBED_BATCH` | no | 32 | Chunks per embedding batch during ingestion. |
| `KNOWLEDGE_PAGE_LIMITS` | no | empty | Comma-separated `source_id:max_pages`. Used only if a full ingestion exceeds time or memory; the limit is recorded on the document. |
| `KNOWLEDGE_GRAPH_MAX_DEPTH` | no | 5 | Upper bound for graph traversal depth (default call depth is 3). |
| `GROQ_REASONING_MODEL` | no | `openai/gpt-oss-20b` | Groq text model for incident reasoning (Spec 07). `openai/gpt-oss-120b` is opt-in. Availability is checked only by the opt-in live test. |
| `INTELLIGENCE_LLM_TIMEOUT_SECONDS` | no | 45 | Timeout for each incident reasoning call. Retries are bounded by `JOB_MAX_ATTEMPTS`. |
| `INTELLIGENCE_RETRIEVAL_LIMIT` / `INTELLIGENCE_GRAPH_DEPTH` / `INTELLIGENCE_MAX_PATHS` | no | 6 / 3 / 20 | Chunks retrieved per incident, graph traversal depth and maximum backward or forward paths kept. |
| `INTELLIGENCE_GENERATE_MAX_PER_HOUR` | no | 10 | Hourly limit on staff reanalysis requests, per user and per incident. |
| `PRIORITY_W_SEVERITY` / `_CASCADING` / `_SAFETY` / `_POPULATION` / `_CRITICAL_INFRA` / `_RECURRENCE` / `_WAITING` | no | 0.25 / 0.25 / 0.20 / 0.10 / 0.10 / 0.05 / 0.05 | Heuristic priority weights. Startup fails unless they sum to 1 within 0.001. Missing core signals (severity, cascading risk, safety, waiting) count as 0; missing optional signals (population, critical infrastructure, recurrence) are excluded from the denominator. Population is always missing in this phase. |
| `PRIORITY_BAND_CRITICAL` / `_HIGH` / `_MODERATE` | no | 80 / 60 / 35 | Score thresholds (0 to 100) for the bands; must be strictly descending. Safety override rules force `critical` regardless of score. |
| `PRIORITY_WAITING_FULL_HOURS` | no | 168 | Waiting time at which the waiting component reaches 1. |
| `SLA_RESPONSE_MINUTES_CRITICAL` / `_HIGH` / `_MODERATE` / `_LOW` | no | 15 / 120 / 1440 / 2880 | Spec 08 demonstration response targets per task priority band (until acknowledgement). Not official commitments; computed on read, no scheduler. |
| `SLA_RESOLUTION_HOURS_CRITICAL` / `_HIGH` / `_MODERATE` / `_LOW` | no | 24 / 24 / 72 / 168 | Spec 08 demonstration resolution targets per task priority band (until completion or cancellation). |
| `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` | no | – | Read only by `scripts/bootstrap_admin.py`. Prefer the hidden prompt. |
| `PUBLIC_SANDBOX_ENABLED` | no | `false` | Enables passwordless, read-only sandbox sessions for the five fixed accounts. Set only on a synthetic-data deployment. |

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
