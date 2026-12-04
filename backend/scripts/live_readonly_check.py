"""Read-only live database summary (Spec 12, Requirement 1). Prints counts only, never row contents or URLs.

Run from backend/:  python -m scripts.live_readonly_check
"""

from __future__ import annotations

import asyncio

from sqlalchemy import text

QUERIES = {
    "complaints": "SELECT count(*) FROM complaints",
    "complaints_with_location": "SELECT count(*) FROM complaints WHERE location IS NOT NULL",
    "incidents_by_status": "SELECT status, count(*) FROM incidents GROUP BY status ORDER BY status",
    "active_memberships": "SELECT count(*) FROM incident_complaints WHERE removed_at IS NULL",
    "knowledge_documents_by_status": "SELECT status, count(*) FROM knowledge_documents GROUP BY status",
    "knowledge_chunks": "SELECT count(*) FROM knowledge_chunks",
    "chunks_with_embedding": "SELECT count(*) FROM knowledge_chunks WHERE embedding IS NOT NULL",
    "intelligence_by_status": "SELECT status, count(*) FROM incident_intelligence GROUP BY status ORDER BY status",
    "repair_plans_by_status": "SELECT status, count(*) FROM repair_plans GROUP BY status",
    "department_tasks": "SELECT count(*) FROM department_tasks",
    "jobs_by_kind_status": "SELECT kind, status, count(*) FROM processing_jobs GROUP BY kind, status ORDER BY kind, status",
    "postgis_distance_m": "SELECT round(ST_Distance(ST_MakePoint(80.27, 13.08)::geography, "
                          "ST_MakePoint(80.2701, 13.08)::geography)::numeric, 1)",
    "pgvector_cosine": "SELECT round((embedding <=> embedding)::numeric, 6) FROM knowledge_chunks "
                       "WHERE embedding IS NOT NULL LIMIT 1",
}


async def main() -> None:
    from app.core.database import get_session_factory

    factory = get_session_factory()
    async with factory() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        await session.execute(text("SET LOCAL search_path TO \"$user\", public, extensions"))
        for name, sql in QUERIES.items():
            rows = (await session.execute(text(sql))).all()
            value = rows[0][0] if len(rows) == 1 and len(rows[0]) == 1 else [tuple(r) for r in rows]
            print(f"{name}: {value}")
        await session.rollback()
    from app.core.database import dispose_engine

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
