"""Database constraints for incidents and correlation candidates (Spec 05, Requirement 3.6)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.core.timeutil import utcnow
from app.modules.complaints.models import Complaint
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "versions" / "0005_correlation.py"


async def _complaints(session, n: int) -> list[Complaint]:
    rows = [Complaint(reference=f"CS-2026-TEST000{i}", submission_type="citizen") for i in range(n)]
    session.add_all(rows)
    await session.flush()
    return rows


async def test_one_active_membership_per_complaint_with_history(auth_db):
    async with auth_db() as session:
        (c,) = await _complaints(session, 1)
        a = Incident(reference="INC-2026-AAAAAAAA")
        b = Incident(reference="INC-2026-BBBBBBBB")
        session.add_all([a, b])
        await session.flush()
        first = IncidentComplaint(incident_id=a.id, complaint_id=c.id, source="seed")
        session.add(first)
        await session.flush()

        # Removed memberships stay as history and free the complaint for another incident.
        first.removed_at = utcnow()
        first.removed_reason = "split"
        session.add(IncidentComplaint(incident_id=b.id, complaint_id=c.id, source="split"))
        await session.flush()

        session.add(IncidentComplaint(incident_id=a.id, complaint_id=c.id, source="approved"))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_candidate_unique_per_pair_and_engine_version(auth_db):
    async with auth_db() as session:
        c1, c2 = await _complaints(session, 2)

        def candidate(version: str) -> CorrelationCandidate:
            return CorrelationCandidate(
                complaint_id=c1.id, related_complaint_id=c2.id, engine_version=version,
                rules_version="2026.12-r1", total_score=0.5,
            )

        session.add_all([candidate("v1"), candidate("v2")])
        await session.flush()
        session.add(candidate("v1"))
        with pytest.raises(IntegrityError):
            await session.flush()


def test_migration_0005_chain_and_postgres_ddl():
    spec = importlib.util.spec_from_file_location("migration_0005", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == ("0005", "0004")
    source = MIGRATION.read_text(encoding="utf-8")
    assert "GENERATED ALWAYS AS" in source and "USING gist (location)" in source
    assert "vector({EMBEDDING_DIMS})" in source and module.EMBEDDING_DIMS == 384
    assert "DROP EXTENSION" not in source


def test_migration_0006_merged_status_and_consistency_check():
    path = MIGRATION.with_name("0006_checkpoint_hardening.py")
    spec = importlib.util.spec_from_file_location("migration_0006", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == ("0006", "0005")
    source = path.read_text(encoding="utf-8")
    assert "status IN ('open', 'merged')" in source
    assert "(status = 'merged') = (merged_into_id IS NOT NULL)" in source
    # The data fix runs before the consistency check is created.
    assert source.index("SET status = 'merged'") < source.index("op.create_check_constraint(\n        _MERGED_CK")


def test_migration_0006_embedding_versions_section():
    path = MIGRATION.with_name("0006_checkpoint_hardening.py")
    spec = importlib.util.spec_from_file_location("migration_0006_emb", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # 0005 left the single-column unique constraint unnamed: PostgreSQL's default name.
    assert module._EMB_OLD_UNIQUE_DEFAULT == "complaint_embeddings_complaint_id_key"
    assert module._EMB_VERSION_UNIQUE == "uq_complaint_embeddings_complaint_version"
    source = path.read_text(encoding="utf-8")
    assert '["complaint_id", "analysis_version"]' in source
    assert "op.create_index(_EMB_COMPLAINT_INDEX" in source
    assert "e.analysis_version IS NULL" in source  # backfill from complaints.analysis_version
    # Downgrade refuses (RAISE) rather than deleting rows when versions would collide.
    down = source[source.index("def _downgrade_embedding_versions"):source.index("# Entry points")]
    assert "RAISE EXCEPTION" in down and "HAVING count(*) > 1" in down and "DELETE FROM" not in down.upper()
    # Upgrade order: section 1 then 2; downgrade reverses it.
    up_body = source[source.index("def upgrade()"):source.index("def downgrade()")]
    down_body = source[source.index("def downgrade()"):]
    assert up_body.index("_upgrade_incident_status") < up_body.index("_upgrade_embedding_versions")
    assert down_body.index("_downgrade_embedding_versions") < down_body.index("_downgrade_incident_status")


def test_model_embedding_unique_per_complaint_version():
    from app.intelligence.models import ComplaintEmbedding

    table = ComplaintEmbedding.__table__
    uniques = {tuple(c.name for c in u.columns) for u in table.constraints if isinstance(u, sa.UniqueConstraint)}
    assert ("complaint_id", "analysis_version") in uniques and ("complaint_id",) not in uniques
    assert not table.c.complaint_id.unique and not table.c.analysis_version.nullable
