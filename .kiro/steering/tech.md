---
inclusion: always
---
# Technology and engineering standards

Target incremental cost INR 0; verify free quotas and availability before enabling services. Never enable paid overages without approval.
- Frontend: React, TypeScript, Vite, Tailwind CSS, shadcn/ui, React Leaflet, OpenStreetMap (respect tile policy), vite-plugin-pwa/Workbox.
- Backend: Python, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Argon2, JWT, pytest.
- Data: Supabase PostgreSQL, PostGIS geography(Point,4326), pgvector, private Supabase Storage. UUID keys, UTC timestamps, JSONB for versioned AI results. NetworkX for curated graph traversal.
- AI: Groq Whisper speech, configurable Groq text LLMs and Gemini vision model; proposed model IDs whisper-large-v3, openai/gpt-oss-20b, openai/gpt-oss-120b, gemini-2.5-flash-lite. Verify availability; abstract providers. Local all-MiniLM-L6-v2 embeddings (384 dimensions), LangChain retrieval, Pillow/ImageHash, SHA256. Evaluate multilingual retrieval; preserve original Tamil and translate for English-oriented embeddings if needed.
- Deploy: Render static frontend and free backend, Supabase data/storage, GitHub. Free hosting sleeps and has limited memory; test lightweight embeddings and startup recovery. No guarantee of continuous SLA processing.
- Use persistent PostgreSQL jobs with atomic claims, leases, bounded retries and idempotent writes. In-process worker is acceptable for demo; no Redis/Celery required. Check overdue SLAs on startup and periodic/request-triggered checks.
- REST /api/v1, JSON, multipart uploads, 202 for durable async submission, pagination, consistent errors and OpenAPI. Validate structured AI output; timeouts and bounded retries for providers.
- Use environment configuration, .env.example placeholders, pinned compatible dependencies, type hints, migrations, unit/integration tests and frontend type checks. Never commit secrets. Do not claim tests pass unless run.
- Prefer smallest working vertical slice; no unnecessary dependencies or paid services. Keep AI failures recoverable and surface processing status.
