"""Phase 3 checkpoint hardening.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04

Sections (each has an upgrade and a downgrade helper; downgrade runs them in
reverse order):

1. Merged incident lifecycle (Spec 05, Requirements 4.6 and 4.7).
   - `ck_incidents_status` now allows `open` and `merged`.
   - Data fix: incidents merged under 0005 (merged_into_id set, status still
     `open`) become `merged`.
   - New `ck_incidents_merged_consistent`: status = 'merged' if and only if
     merged_into_id IS NOT NULL.
   Downgrade is lossless: 0005 derived "merged" from merged_into_id, so merged
   rows go back to status `open` with merged_into_id kept.

2. Embedding versions per analysis version (Spec 05, Requirements 1.2, 1.6).
   - Drops 0005's single-column unique constraint on
     complaint_embeddings.complaint_id (PostgreSQL default name
     `complaint_embeddings_complaint_id_key`, looked up from pg_constraint).
   - Adds `uq_complaint_embeddings_complaint_version` (complaint_id,
     analysis_version) and index `ix_complaint_embeddings_complaint`.
   - analysis_version stays NOT NULL (defensive backfill from
     complaints.analysis_version for any NULL).
   Earlier-version rows are kept. Downgrade restores single-column uniqueness
   only when every complaint has at most one row; otherwise it raises a clear
   error and deletes nothing.
   Added to this revision before 0006 is applied to any live database.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ------------------------------------------------------------------ #
# Section 1: merged incident lifecycle
# ------------------------------------------------------------------ #

_STATUS_CK = "ck_incidents_status"
_MERGED_CK = "ck_incidents_merged_consistent"


def _upgrade_incident_status() -> None:
    op.drop_constraint(_STATUS_CK, "incidents", type_="check")
    op.create_check_constraint(_STATUS_CK, "incidents", "status IN ('open', 'merged')")
    op.execute("UPDATE incidents SET status = 'merged' WHERE merged_into_id IS NOT NULL AND status <> 'merged'")
    op.create_check_constraint(
        _MERGED_CK, "incidents", "(status = 'merged') = (merged_into_id IS NOT NULL)"
    )


def _downgrade_incident_status() -> None:
    op.drop_constraint(_MERGED_CK, "incidents", type_="check")
    op.execute("UPDATE incidents SET status = 'open' WHERE status = 'merged'")
    op.drop_constraint(_STATUS_CK, "incidents", type_="check")
    op.create_check_constraint(_STATUS_CK, "incidents", "status IN ('open')")


# ------------------------------------------------------------------ #
# Section 2: embedding versions
# ------------------------------------------------------------------ #

_EMB_TABLE = "complaint_embeddings"
# 0005 declared `complaint_id ... unique=True` without a name, so PostgreSQL
# named it `<table>_<column>_key`. The live name is looked up when online.
_EMB_OLD_UNIQUE_DEFAULT = "complaint_embeddings_complaint_id_key"
_EMB_VERSION_UNIQUE = "uq_complaint_embeddings_complaint_version"
_EMB_COMPLAINT_INDEX = "ix_complaint_embeddings_complaint"


def _old_embedding_unique_name() -> str | None:
    """Name of the single-column unique constraint on complaint_embeddings.complaint_id."""
    if op.get_context().as_sql:  # offline rendering: assume the PostgreSQL default name
        return _EMB_OLD_UNIQUE_DEFAULT
    return op.get_bind().execute(sa.text(
        "SELECT con.conname FROM pg_constraint con "
        "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = ALL (con.conkey) "
        "WHERE con.conrelid = to_regclass('complaint_embeddings') AND con.contype = 'u' "
        "AND array_length(con.conkey, 1) = 1 AND a.attname = 'complaint_id'"
    )).scalar()


def _upgrade_embedding_versions() -> None:
    # Defensive backfill: 0005 already declares analysis_version NOT NULL DEFAULT 1,
    # so this normally touches no rows.
    op.execute(
        "UPDATE complaint_embeddings e SET analysis_version = c.analysis_version "
        "FROM complaints c WHERE c.id = e.complaint_id AND e.analysis_version IS NULL"
    )
    op.alter_column(_EMB_TABLE, "analysis_version", existing_type=sa.Integer(), nullable=False)
    old = _old_embedding_unique_name()
    if old:
        op.drop_constraint(old, _EMB_TABLE, type_="unique")
    op.create_unique_constraint(_EMB_VERSION_UNIQUE, _EMB_TABLE, ["complaint_id", "analysis_version"])
    op.create_index(_EMB_COMPLAINT_INDEX, _EMB_TABLE, ["complaint_id"])


def _downgrade_embedding_versions() -> None:
    # Restoring one-row-per-complaint uniqueness would require deleting history.
    # Refuse instead of deleting data.
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM complaint_embeddings GROUP BY complaint_id HAVING count(*) > 1) THEN "
        "RAISE EXCEPTION 'Cannot downgrade 0006: some complaints have embeddings for more than one "
        "analysis version. Remove the extra versions deliberately before downgrading; this migration "
        "does not delete data.'; "
        "END IF; END $$"
    )
    op.drop_index(_EMB_COMPLAINT_INDEX, table_name=_EMB_TABLE)
    op.drop_constraint(_EMB_VERSION_UNIQUE, _EMB_TABLE, type_="unique")
    op.create_unique_constraint(_EMB_OLD_UNIQUE_DEFAULT, _EMB_TABLE, ["complaint_id"])


# ------------------------------------------------------------------ #
# Entry points
# ------------------------------------------------------------------ #


def upgrade() -> None:
    _upgrade_incident_status()
    _upgrade_embedding_versions()


def downgrade() -> None:
    _downgrade_embedding_versions()
    _downgrade_incident_status()
