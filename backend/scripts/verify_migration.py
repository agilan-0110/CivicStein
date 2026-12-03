"""Opt-in, non-destructive live migration verification.

    python -m scripts.verify_migration --live

Runs `alembic upgrade head` only (never downgrade, drop or truncate) against
the configured development database, then checks the revision, the five
departments and the expected tables. Prints no credentials.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

EXPECTED_TABLES = {
    "departments", "users", "auth_sessions", "activation_tokens", "rate_limit_counters", "audit_logs",
    "complaints", "evidence", "complaint_status_history", "ai_analyses", "processing_jobs",
    "complaint_embeddings", "incidents", "incident_complaints", "correlation_candidates", "incident_events",
}
# Phase 4+ tables must not exist yet.
OUT_OF_SCOPE_TABLES = {"knowledge_documents", "knowledge_chunks", "graph_nodes", "graph_edges", "department_tasks"}
EXPECTED_DEPARTMENTS = ["drainage", "electricity", "roads", "streetlights", "water_supply"]


def _constraints(conn, text) -> dict[tuple[str, str], str]:
    """(table, constraint name) -> definition for the incident and embedding tables."""
    rows = conn.execute(text(
        "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid IN ('incidents'::regclass, 'complaint_embeddings'::regclass) AND contype IN ('c', 'u')"
    )).all()
    return {(t, n): d for t, n, d in rows}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--live" not in argv and os.environ.get("CIVICSTEIN_VERIFY_LIVE") != "1":
        print("Live verification not requested. Pass --live to run against the configured database.")
        return 0

    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.pool import NullPool

    from app.core.config import get_settings
    from app.core.exceptions import ConfigurationError

    try:
        url = get_settings().alembic_database_url
    except ConfigurationError:
        print("Database configuration is missing or invalid; nothing was run.")
        return 2
    if not url:
        print("No database URL configured; nothing was run.")
        return 2

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "head")
    head = ScriptDirectory.from_config(config).get_current_head()

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            departments = list(conn.execute(text("SELECT code FROM departments ORDER BY code")).scalars())
            tables = set(inspect(conn).get_table_names())
            constraints = _constraints(conn, text)
    finally:
        engine.dispose()

    checks = {
        "revision_is_head": revision == head,
        "five_departments_once": departments == EXPECTED_DEPARTMENTS,
        "expected_tables_present": EXPECTED_TABLES <= tables,
        "no_out_of_scope_tables": not OUT_OF_SCOPE_TABLES & tables,
        # Migration 0006: merged lifecycle checks and per-version embedding uniqueness.
        "incident_status_allows_merged": "'merged'" in constraints.get(("incidents", "ck_incidents_status"), ""),
        "incident_merged_consistency_check": ("incidents", "ck_incidents_merged_consistent") in constraints,
        "embedding_unique_per_version": constraints.get(
            ("complaint_embeddings", "uq_complaint_embeddings_complaint_version"), ""
        ).replace(" ", "") == "UNIQUE(complaint_id,analysis_version)",
        "embedding_single_column_unique_removed": not any(
            t == "complaint_embeddings" and d.replace(" ", "") == "UNIQUE(complaint_id)"
            for (t, _), d in constraints.items()
        ),
    }
    print(f"Alembic revision: {revision} (head {head})")
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
