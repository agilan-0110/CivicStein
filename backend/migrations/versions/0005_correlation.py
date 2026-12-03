"""PostGIS, pgvector, complaint location, embeddings, incidents and correlation.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03

Extensions are created WITH SCHEMA extensions when that schema exists
(Supabase), otherwise in the default schema. Type and function references in
the generated column and the vector column are qualified with the schema the
extension actually lives in, so the generated expression does not depend on
the session search_path. ST_MakePoint, ST_SetSRID and the geometry ->
geography cast are IMMUTABLE, as required for a STORED generated column.

Downgrade drops the tables and columns added here but leaves the postgis and
vector extensions installed: other objects (or Supabase itself) may depend on
them, and dropping an extension is not needed to restore revision 0004.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIMS = 384
_ACTIVE = "removed_at IS NULL"


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text(f"'{default}'::jsonb"))


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _ensure_extension(name: str) -> str:
    """Create the extension if missing and return its (quoted) schema."""
    if op.get_context().as_sql:  # offline rendering: assume the Supabase layout
        op.execute(f"CREATE EXTENSION IF NOT EXISTS {name} WITH SCHEMA extensions")
        return "extensions"
    bind = op.get_bind()
    has_extensions_schema = bind.execute(
        sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'extensions'")
    ).scalar() is not None
    schema_clause = " WITH SCHEMA extensions" if has_extensions_schema else ""
    op.execute(f"CREATE EXTENSION IF NOT EXISTS {name}{schema_clause}")
    schema = bind.execute(
        sa.text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = :name"
        ),
        {"name": name},
    ).scalar_one()
    return _quote(schema)


def upgrade() -> None:
    postgis = _ensure_extension("postgis")
    vector = _ensure_extension("vector")

    op.add_column("complaints", sa.Column("analysis_version", sa.Integer(), nullable=False, server_default="1"))
    op.execute(
        "ALTER TABLE complaints ADD COLUMN location "
        f"{postgis}.geography(Point, 4326) GENERATED ALWAYS AS ("
        "CASE WHEN latitude IS NULL OR longitude IS NULL THEN NULL "
        f"ELSE {postgis}.st_setsrid({postgis}.st_makepoint(longitude, latitude), 4326)::{postgis}.geography(Point, 4326) "
        "END) STORED"
    )
    op.execute("CREATE INDEX ix_complaints_location ON complaints USING gist (location)")

    op.create_table(
        "complaint_embeddings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("analysis_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("dims", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.Text(), nullable=False),  # retyped to vector below
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(f"dims = {EMBEDDING_DIMS}", name="ck_complaint_embeddings_dims"),
        sa.CheckConstraint(
            _in("source", ("description", "transcript_en", "translation_en")), name="ck_complaint_embeddings_source"
        ),
    )
    op.execute(
        f"ALTER TABLE complaint_embeddings ALTER COLUMN embedding TYPE {vector}.vector({EMBEDDING_DIMS}) "
        f"USING embedding::{vector}.vector({EMBEDDING_DIMS})"
    )

    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("reference", sa.String(20), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        _json("domains", "[]"),
        sa.Column("primary_domain", sa.String(32), nullable=True),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("centroid_latitude", sa.Float(), nullable=True),
        sa.Column("centroid_longitude", sa.Float(), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by_type", sa.String(16), nullable=False, server_default="system"),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(_in("status", ("open",)), name="ck_incidents_status"),
        sa.CheckConstraint(_in("created_by_type", ("system", "user")), name="ck_incidents_created_by_type"),
        sa.CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_incidents_not_self_merged"),
    )
    op.create_index("ix_incidents_status_updated", "incidents", ["status", "updated_at"])
    op.create_index("ix_incidents_merged_into", "incidents", ["merged_into_id"])

    op.create_table(
        "incident_complaints",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("added_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _now("created_at"),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_reason", sa.String(500), nullable=True),
        sa.Column("removed_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint(
            _in("source", ("seed", "auto", "approved", "merge", "split")), name="ck_incident_complaints_source"
        ),
    )
    op.create_index(
        "uq_incident_complaints_active_complaint", "incident_complaints", ["complaint_id"],
        unique=True, postgresql_where=sa.text(_ACTIVE),
    )
    op.create_index("ix_incident_complaints_incident", "incident_complaints", ["incident_id", "removed_at"])
    op.create_index("ix_incident_complaints_complaint", "incident_complaints", ["complaint_id", "created_at"])

    op.create_table(
        "correlation_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("related_complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("rules_version", sa.String(32), nullable=False),
        sa.Column("total_score", sa.Float(), nullable=False),
        _json("components", "{}"),
        _json("missing", "[]"),
        sa.Column("eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("auto_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cross_category", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("distance_m", sa.Float(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="proposed"),
        sa.Column("decided_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(500), nullable=True),
        _now("created_at"),
        sa.UniqueConstraint(
            "complaint_id", "related_complaint_id", "engine_version", name="uq_correlation_candidates_pair_version"
        ),
        sa.CheckConstraint(
            _in("status", ("proposed", "auto_approved", "approved", "rejected", "not_eligible")),
            name="ck_correlation_candidates_status",
        ),
        sa.CheckConstraint("complaint_id <> related_complaint_id", name="ck_correlation_candidates_distinct"),
        sa.CheckConstraint("total_score >= 0 AND total_score <= 1", name="ck_correlation_candidates_total_range"),
    )
    op.create_index("ix_correlation_candidates_status_created", "correlation_candidates", ["status", "created_at"])
    op.create_index("ix_correlation_candidates_related", "correlation_candidates", ["related_complaint_id"])

    op.create_table(
        "incident_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("correlation_candidates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_type", sa.String(24), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        _json("detail", "{}"),
        _now("created_at"),
        sa.CheckConstraint(
            _in("event_type", ("created", "auto_grouped", "approved", "rejected", "merged", "split")),
            name="ck_incident_events_type",
        ),
        sa.CheckConstraint(_in("actor_type", ("system", "user")), name="ck_incident_events_actor_type"),
    )
    op.create_index("ix_incident_events_incident_created", "incident_events", ["incident_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_incident_events_incident_created", table_name="incident_events")
    op.drop_table("incident_events")
    op.drop_index("ix_correlation_candidates_related", table_name="correlation_candidates")
    op.drop_index("ix_correlation_candidates_status_created", table_name="correlation_candidates")
    op.drop_table("correlation_candidates")
    op.drop_index("ix_incident_complaints_complaint", table_name="incident_complaints")
    op.drop_index("ix_incident_complaints_incident", table_name="incident_complaints")
    op.drop_index("uq_incident_complaints_active_complaint", table_name="incident_complaints")
    op.drop_table("incident_complaints")
    op.drop_index("ix_incidents_merged_into", table_name="incidents")
    op.drop_index("ix_incidents_status_updated", table_name="incidents")
    op.drop_table("incidents")
    op.drop_table("complaint_embeddings")
    op.execute("DROP INDEX IF EXISTS ix_complaints_location")
    op.drop_column("complaints", "location")
    op.drop_column("complaints", "analysis_version")
    # postgis and vector extensions are intentionally left installed (see module docstring).
