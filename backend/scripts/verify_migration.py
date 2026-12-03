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
}
# Phase 3 tables must not exist yet.
OUT_OF_SCOPE_TABLES = {"incidents", "incident_complaints", "correlation_candidates", "knowledge_chunks", "graph_nodes"}
EXPECTED_DEPARTMENTS = ["drainage", "electricity", "roads", "streetlights", "water_supply"]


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
    finally:
        engine.dispose()

    checks = {
        "revision_is_head": revision == head,
        "five_departments_once": departments == EXPECTED_DEPARTMENTS,
        "expected_tables_present": EXPECTED_TABLES <= tables,
        "no_out_of_scope_tables": not OUT_OF_SCOPE_TABLES & tables,
    }
    print(f"Alembic revision: {revision} (head {head})")
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
