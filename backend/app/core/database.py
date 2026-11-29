"""
Async SQLAlchemy database engine, session factory and base model class.

Connection strategy:
  - Direct connection (recommended):
      DB_POOL_SIZE=2 (default), DB_MAX_OVERFLOW=3
  - Session pooler (PgBouncer session mode):
      Same pool settings as direct; compatible with prepared statements.
  - Transaction pooler (PgBouncer transaction mode, port 6543):
      DB_POOL_SIZE=0 activates NullPool.
      statement_cache_size=0 is passed to asyncpg to disable prepared
      statements, which are incompatible with transaction-mode pooling.

NullPool note: When DB_POOL_SIZE == 0, NullPool is used. NullPool does NOT
accept pool_size, max_overflow or pool_timeout arguments — those kwargs are
only passed when a real pool is configured.

Obtain the exact hostname, username and port for your connection mode from
the Supabase project's Connect dialog. Do not construct or guess these values.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)

# Module-level engine and session factory, initialised lazily on first call.
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _make_engine() -> AsyncEngine:
    """
    Create the async SQLAlchemy engine using settings from the environment.

    Called once at application startup. Pool configuration is branch-selected
    based on DB_POOL_SIZE so that NullPool never receives pool_size,
    max_overflow or pool_timeout, which it does not support.
    """
    from app.core.config import get_settings

    settings = get_settings()

    base_kwargs: dict = {"echo": settings.DEBUG}

    if settings.DB_POOL_SIZE == 0:
        # Transaction-mode pooler path:
        # - NullPool: a new connection is created for every session and
        #   closed immediately after; SQLAlchemy keeps no pool of its own.
        # - statement_cache_size=0: disables asyncpg's server-side prepared
        #   statement cache, which PgBouncer transaction mode does not support.
        base_kwargs["poolclass"] = NullPool
        base_kwargs["connect_args"] = {"statement_cache_size": 0}
        logger.info("Database engine: NullPool (transaction-mode pooler)")
    else:
        # Direct connection or session pooler:
        # Standard pool parameters; asyncpg prepared statements work normally.
        base_kwargs["pool_size"] = settings.DB_POOL_SIZE
        base_kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW
        base_kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT
        base_kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE
        logger.info(
            "Database engine: pool_size=%d, max_overflow=%d",
            settings.DB_POOL_SIZE,
            settings.DB_MAX_OVERFLOW,
        )

    return create_async_engine(settings.DATABASE_URL, **base_kwargs)


def get_engine() -> AsyncEngine:
    """Return the module-level engine, creating it on first call."""
    global _engine
    if _engine is None:
        _engine = _make_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the module-level session factory, creating it on first call."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            get_engine(), expire_on_commit=False
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an AsyncSession.

    Usage:
        @router.get("/example")
        async def example(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with get_session_factory()() as session:
        try:
            yield session
        finally:
            await session.close()


async def check_database_connection(session: AsyncSession) -> bool:
    """
    Run a trivial query to verify the database is reachable.
    Returns True on success, False on any exception.
    Used by the readiness endpoint only.
    """
    try:
        await session.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Database connectivity check failed: %s", exc)
        return False


async def dispose_engine() -> None:
    """
    Dispose the engine connection pool.
    Called from the application lifespan shutdown handler.
    """
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("Database engine disposed")


# ------------------------------------------------------------------ #
# Declarative base for all SQLAlchemy models
# ------------------------------------------------------------------ #


class Base(DeclarativeBase):
    """
    Base class for all CivicStein ORM models.

    Import and subclass this in every models.py file. Alembic uses
    Base.metadata for autogeneration of migration scripts.
    """
    pass
