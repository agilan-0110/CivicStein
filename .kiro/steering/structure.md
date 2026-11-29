---
inclusion: always
---
# Architecture and structure

Modular monolith, one FastAPI deployment, one React PWA, one PostgreSQL database. Implement incrementally, not all directories at once.

- .kiro/steering, .kiro/specs, .kiro/hooks: persistent guidance and genuine Kiro development artifacts; keep in version control.
- backend/app/main.py; core/ (config, database, security, exceptions, logging); modules/ (auth, users, complaints, evidence, incidents, departments, tasks, sla, community, notifications, analytics); intelligence/ (speech, vision, verification, classification, correlation, embeddings, rag, knowledge_graph, reasoning, risk, prompts, providers, pipeline.py); integrations/storage.py; workers/.
- Each substantial backend module uses router.py, schemas.py, models.py, service.py, repository.py as needed. Routers validate and authorize, services implement business rules, repositories handle persistence. Avoid circular imports.
- backend/migrations, scripts, tests, requirements.txt, alembic.ini, Dockerfile, .env.example.
- frontend/src/components, features/{auth,citizen,department,complaints,incidents,maps,notifications}, hooks, layouts, services, types, utils; public/.
- knowledge/documents, graph/nodes.json, graph/edges.json, rules, sources.json; evaluation/datasets, test_cases, metrics, results; docs/PRD.md, ARCHITECTURE.md, DATABASE.md, API.md, KIRO_USAGE.md; README.md, LICENSE, render.yaml, AGENTS.md.

## Data model
Target tables: users, departments, complaints, evidence, incidents, incident_complaints, ai_analyses, correlation_candidates, department_tasks, task_dependencies, sla_policies, sla_escalations, incident_participants, resolution_feedback, knowledge_documents, knowledge_chunks, graph_nodes, graph_edges, notifications, audit_logs, processing_jobs, status_history. Add refresh-session persistence if refresh tokens are implemented.
Complaints have nullable citizen_id, submission_type, tracking_token_hash, claimed_at. Evidence belongs to exactly one complaint or task. One active incident association per complaint; retain association history. Version analyses; retain audit and status history. Prevent cyclic task dependencies. Use unique participant per incident/user and unique readable ticket numbers. Add spatial GiST indexes; exact vector search is sufficient initially.

## API conventions
/auth, /users, /complaints, /incidents, /intelligence, /departments, /tasks, /public, /sla, /knowledge, /notifications, /admin, /health, /ready. Use dedicated workflow actions for approval, assignment, verification, closure and reopening; no arbitrary status patch. Public maps use sanitized GeoJSON (longitude first). Register static routes before conflicting dynamic routes. Keep database transactions and authorization explicit.

## Workflow
Spec requirements -> design -> tasks -> implementation -> tests -> review -> commit. Maintain KIRO_USAGE.md with actual examples. Supporting agents may review and polish; do not fabricate Kiro usage or overwrite concurrent work.
