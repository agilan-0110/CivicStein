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
single-use activation link. See `docs/ENVIRONMENT.md` for every setting.
## Hackathon

- **Event:** Kiroween
- **Category:** Frankenstein
- **Project:** CivicStein

## Project Status

Under active development.

## Disclaimer

CivicStein is a simulated municipal infrastructure platform built for demonstration purposes. It is not an official government service. AI-generated assessments require appropriate human verification.

## License

MIT License.