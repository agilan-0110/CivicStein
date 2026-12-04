"""Context_Fingerprint for incident intelligence results (Spec 07, Requirement 6.4).

`sha256(json.dumps({"members": sorted([[str(id), analysis_version]]),
"graph_version": ..., "knowledge_version": ...}, sort_keys=True))`.

The graph and knowledge versions are parameters so callers (the job, the API,
tests) control them. `current_graph_version()` and `current_knowledge_version()`
resolve them lazily from Spec 06 (`app.knowledge.graph.get_knowledge_graph()
.graph_version` and `app.knowledge.ingest.INGESTION_VERSION`) and return
"unknown" when that module is unavailable or fails to load, so the fingerprint
never blocks a job. A fingerprint computed with "unknown" differs from one
computed with a real version, which reports the result as stale; that errs
toward re-analysis.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.complaints.models import Complaint
from app.modules.incidents.models import IncidentComplaint

UNKNOWN_VERSION = "unknown"


def context_fingerprint(
    members: Iterable[tuple[uuid.UUID | str, int | None]], *, graph_version: str | None, knowledge_version: str | None
) -> str:
    """Order-independent digest of (member id, analysis version) pairs plus versions."""
    pairs = sorted(([str(cid), None if v is None else int(v)] for cid, v in members),
                   key=lambda p: (p[0], -1 if p[1] is None else p[1]))
    payload = {
        "members": pairs,
        "graph_version": graph_version or UNKNOWN_VERSION,
        "knowledge_version": knowledge_version or UNKNOWN_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def current_graph_version() -> str:
    try:
        from app.knowledge.graph import get_knowledge_graph  # Spec 06; imported lazily

        return str(get_knowledge_graph().graph_version) or UNKNOWN_VERSION
    except Exception:  # noqa: BLE001  (module missing or graph files invalid)
        return UNKNOWN_VERSION


def current_knowledge_version() -> str:
    try:
        from app.knowledge.ingest import INGESTION_VERSION  # Spec 06; imported lazily

        return str(INGESTION_VERSION) or UNKNOWN_VERSION
    except Exception:  # noqa: BLE001
        return UNKNOWN_VERSION


async def active_member_versions(db: AsyncSession, incident_id: uuid.UUID) -> list[tuple[uuid.UUID, int | None]]:
    rows = await db.execute(
        select(Complaint.id, Complaint.analysis_version)
        .join(IncidentComplaint, IncidentComplaint.complaint_id == Complaint.id)
        .where(IncidentComplaint.incident_id == incident_id, IncidentComplaint.removed_at.is_(None))
    )
    return [(cid, version) for cid, version in rows.all()]


async def incident_fingerprint(
    db: AsyncSession, incident_id: uuid.UUID, *, graph_version: str | None = None, knowledge_version: str | None = None
) -> str:
    """Current fingerprint of an incident; versions default to the lazy resolvers."""
    return context_fingerprint(
        await active_member_versions(db, incident_id),
        graph_version=graph_version if graph_version is not None else current_graph_version(),
        knowledge_version=knowledge_version if knowledge_version is not None else current_knowledge_version(),
    )
