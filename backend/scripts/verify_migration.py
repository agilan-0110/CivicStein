"""Opt-in, non-destructive live migration verification.

    python -m scripts.verify_migration --live [--revision 0007]

Runs `alembic upgrade head` (or the given revision) only (never downgrade, drop or truncate) against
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
    "knowledge_documents", "knowledge_chunks",
}
# Tables of later specs must not exist yet. graph_nodes/graph_edges are deferred:
# the curated graph files are the source of truth (Spec 06 design).
OUT_OF_SCOPE_TABLES = {"graph_nodes", "graph_edges"}
# Migration 0009 (Specs 08 and 09); checked only when the database is at 0009 or later.
REPAIR_TABLES = {"repair_plans", "department_tasks", "task_dependencies", "task_events", "task_evidence"}
EXPECTED_DEPARTMENTS = ["drainage", "electricity", "roads", "streetlights", "water_supply"]


def _constraints(conn, text) -> dict[tuple[str, str], str]:
    """(table, constraint name) -> definition for the incident and embedding tables."""
    rows = conn.execute(text(
        "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid IN ('incidents'::regclass, 'complaint_embeddings'::regclass) AND contype IN ('c', 'u')"
    )).all()
    return {(t, n): d for t, n, d in rows}


def _knowledge_columns(conn, text) -> dict[str, object]:
    """Column types of knowledge_chunks plus generated-column and GIN-index flags."""
    rows = conn.execute(text(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attgenerated FROM pg_attribute a "
        "WHERE a.attrelid = 'knowledge_chunks'::regclass AND a.attnum > 0 AND NOT a.attisdropped"
    )).all()
    result: dict[str, object] = {name: type_.split(".")[-1] for name, type_, _ in rows}
    result["_generated"] = any(name == "search_tsv" and gen == "s" for name, _, gen in rows)
    result["_gin_index"] = conn.execute(text(
        "SELECT 1 FROM pg_indexes WHERE tablename = 'knowledge_chunks' "
        "AND indexname = 'ix_knowledge_chunks_search_tsv' AND indexdef ILIKE '%USING gin%'"
    )).scalar() is not None
    return result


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
    script = ScriptDirectory.from_config(config)
    head = script.get_current_head()
    # `--revision REV` upgrades only to REV (e.g. 0007 before a later spec applies 0008).
    target = argv[argv.index("--revision") + 1] if "--revision" in argv[:-1] else "head"
    target = head if target == "head" else script.get_revision(target).revision
    command.upgrade(config, target)

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            departments = list(conn.execute(text("SELECT code FROM departments ORDER BY code")).scalars())
            tables = set(inspect(conn).get_table_names())
            constraints = _constraints(conn, text)
            knowledge = _knowledge_columns(conn, text) if "knowledge_chunks" in tables else {}
            indexes = set(conn.execute(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()")).scalars())
    finally:
        engine.dispose()

    checks = {
        "revision_is_target": revision == target,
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
        # Migration 0007: pgvector embedding, generated tsvector and its GIN index.
        "knowledge_embedding_vector_384": knowledge.get("embedding") == "vector(384)",
        "knowledge_search_tsv_generated": knowledge.get("search_tsv") == "tsvector" and knowledge.get("_generated", False),
        "knowledge_search_tsv_gin_index": knowledge.get("_gin_index", False),
    }
    if str(revision).isdigit() and int(revision) >= 9:
        # Migration 0009: repair orchestration tables and the closed incident status.
        checks["repair_tables_present"] = REPAIR_TABLES <= tables
        checks["incident_status_allows_closed"] = "'closed'" in constraints.get(("incidents", "ck_incidents_status"), "")
        checks["one_approved_plan_index"] = "uq_repair_plans_one_approved" in indexes
    else:
        checks["repair_tables_absent_before_0009"] = not REPAIR_TABLES & tables
    print(f"Alembic revision: {revision} (target {target}, head {head})")
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
