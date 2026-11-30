"""
Alembic migrations environment.

Uses Psycopg 3 (psycopg[binary]) for a synchronous database connection
during migrations. The async driver (asyncpg) used by the application at
runtime is not compatible with Alembic's synchronous migration runner.

URL resolution (in order of precedence):
  1. ALEMBIC_DATABASE_URL env var (must use postgresql+psycopg:// scheme)
  2. DATABASE_URL with +asyncpg replaced by +psycopg

Obtain the correct hostname and port for your Supabase project from the
Connect dialog — use the direct connection (port 5432) for migrations.
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Ensure the backend/app package is importable when running alembic from
# the backend/ directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base  # noqa: E402

# ------------------------------------------------------------------ #
# Alembic config and metadata
# ------------------------------------------------------------------ #

config = context.config

# Override the sqlalchemy.url placeholder with the real URL from Settings
settings = get_settings()

alembic_url: str = settings.ALEMBIC_DATABASE_URL or settings.DATABASE_URL.replace(
    "postgresql+asyncpg://", "postgresql+psycopg://"
)
config.set_main_option(
    "sqlalchemy.url",
    alembic_url.replace("%", "%%")
)


# Point Alembic at all registered models for autogenerate support
target_metadata = Base.metadata


# ------------------------------------------------------------------ #
# Migration runners
# ------------------------------------------------------------------ #


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode (without a live database connection).
    Generates SQL to stdout or a file.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode against a live database.
    Uses a synchronous Psycopg 3 engine.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
