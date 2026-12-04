# CivicStein

**Connecting failures. Reviving cities.**

CivicStein is an AI-powered urban infrastructure intelligence platform designed to bridge the gap between citizens and municipal departments.

## Vision

Transform isolated citizen complaints into connected infrastructure investigations, proactive risk assessments and coordinated departmental resolutions.

## Key Features

- Multilingual voice-based complaint reporting
- Live geotagged photographic evidence
- Hybrid citizen authentication
- Intelligent complaint correlation
- RAG-powered infrastructure knowledge retrieval
- Knowledge graph-based causal reasoning
- Root-cause investigation and cascading risk assessment
- Cross-department repair coordination
- Evidence-based resolution
- Transparent public infrastructure map

## Technology Stack

- **Frontend:** React, TypeScript, Tailwind CSS, PWA
- **Backend:** FastAPI, SQLAlchemy, Alembic
- **Database:** PostgreSQL, PostGIS, pgvector
- **AI:** Groq, Gemini, Whisper, LangChain, NetworkX
- **Infrastructure:** Supabase, Render
- **Development:** Kiro Spec-Driven Development

## Local development

```bash
# Backend (from backend/)
python -m venv .venv
.venv\Scripts\activate                 # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements.txt
copy .env.example .env                 # set the Supabase Session pooler URL and SECRET_KEY
python -m alembic upgrade head
python -m scripts.bootstrap_admin --email admin@example.org   # prompts for a hidden password
uvicorn app.main:app --reload

# Frontend (from frontend/)
npm ci
npm run dev                           # http://localhost:5173, proxies /api to the backend on 8000
```

Staff accounts are created by an administrator in **Administration > Users**, which issues a
single-use activation link. See `docs/ENVIRONMENT.md` for every setting and `docs/DEPLOYMENT.md`
for the Render deployment, judge accounts and free-tier limitations.
## Hackathon

- **Event:** Kiroween
- **Category:** Frankenstein
- **Project:** CivicStein

## Project Status

Under active development. Implemented so far (Specs 01 to 10 in `.kiro/specs/`):

- Phases 1 to 3: hybrid authentication, citizen and guest reporting with private evidence, advisory multimodal AI checks, spatial-semantic correlation into master incidents with human approval.
- Phase 4: audited engineering knowledge base, hybrid retrieval (pgvector, full-text, RRF), a curated source-grounded graph, unverified root cause hypotheses, conditional cascading risks and a heuristic priority score.
- Phase 5: deterministic repair plan proposals that a supervisor must approve, department tasks with a dependency DAG and controlled transitions, field repair evidence, server-side closure gates, demonstration SLA indicators and a public map at `/map` with coarse, sanitized incident data.

- Phase 6: stabilization. A synthetic leak, road damage and waterlogging scenario passed all 20 steps on the live stack (real API, Supabase, Groq and Gemini). Browser acceptance checks passed 28/28. Retrieval now abstains on unrelated queries.
- Pre-deployment checkpoint: supervisors can correct the departments in a repair plan before approval (AI classification is advisory). Live PostgreSQL races for plan approval, task transitions and closure each have exactly one winner. Browser tests cover plan approval, repair photo upload and independent verification.
- Release readiness: Render free-tier configuration (`render.yaml`, build-time model download, one process) and a deployment guide in `docs/DEPLOYMENT.md`. The public deployment has not been smoke-tested yet. Graph edges citing sources without redistribution rights now carry independently worded summaries, not quotations.

Not yet done: community "I'm also affected" participation, notifications, SLA escalation records and deployment. See `docs/KIRO_USAGE.md` for actual test results and limitations.

## Disclaimer

CivicStein is a simulated municipal infrastructure platform built for demonstration purposes. It is not an official government service. AI-generated assessments require appropriate human verification.

## License

MIT License.