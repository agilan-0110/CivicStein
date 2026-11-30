"""
Async SQLAlchemy database engine, session factory and base model class.

Connection strategy:
  - Direct connection (recommended for initial setup):
      DB_POOL_SIZE=2 (default), DB_MAX_OVERFLOW=3
      Hostname and port from Supabase Connect dialog.
  - Session pooler (PgBouncer session mode):
      Same pool settings; compatible with prepared statements.
  - Transaction pooler (PgBouncer transaction mode, port 6543):
      DB_POOL_SIZE=0 activates NullPool.
      statement_cache_size=0 disables asyncpg prepared statements,
      which are incompatible with PgBouncer transaction mode.
      NOTE: Transaction pooler compatibility has not been verified in
      production; test thoroughly before relying on it.

NullPool: does NOT accept pool_size, max_overflow or pool_timeout.
Those kwargs are only passed when DB_POOL_SIZE > 0.

DATABASE_URL contains credentials and is stored as SecretStr.
It is never logged; only the sanitized host portion appears in log output.

Obtain the exact hostname, username and port from the Supabase project's
Connect dialog. Do not construct or guess these values.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from urllib.parse import urlparse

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

# Module-level singletons, lazily initialised.
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

# Timeout (seconds) for the readiness SELECT 1 probe.
_READINESS_TIMEOUT: float = 5.0


def _safe_db_host(url: str) -> str:
    """Return only the host portion of a database URL for safe logging."""
    try:
        parsed = urlparse(url)
        return parsed.hostname or "unknown-host"
    except Exception:
        return "unknown-host"


def _make_engine() -> AsyncEngine:
    """
    Build the async SQLAlchemy engine from Settings.

    Pool configuration is branched on DB_POOL_SIZE so NullPool never
    receives pool_size, max_overflow or pool_timeout, which it does
    not support and will raise on.
    """
    from app.core.config import get_settings

    settings = get_settings()
    raw_url = settings.database_url  # unwrapped from SecretStr here only

    base_kwargs: dict = {"echo": settings.DEBUG}

    if settings.DB_POOL_SIZE == 0:
        # Transaction-mode pooler:
        # NullPool + disable asyncpg prepared-statement cache.
        base_kwargs["poolclass"] = NullPool
        base_kwargs["connect_args"] = {"statement_cache_size": 0}
        logger.info(
            "Database engine created: NullPool (transaction-mode pooler), host=%s",
            _safe_db_host(raw_url),
        )
    else:
        base_kwargs["pool_size"] = settings.DB_POOL_SIZE
        base_kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW
        base_kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT
        base_kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE
        # pool_pre_ping tests the connection before returning it from the pool,
        # automatically recycling stale connections after Supabase idle timeouts.
        base_kwargs["pool_pre_ping"] = True
        logger.info(
            "Database engine created: pool_size=%d, max_overflow=%d, host=%s",
            settings.DB_POOL_SIZE,
            settings.DB_MAX_OVERFLOW,
            _safe_db_host(raw_url),
        )

    return create_async_engine(raw_url, **base_kwargs)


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
    FastAPI dependency that yields an AsyncSession per request.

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
    Run SELECT 1 to verify the database is reachable.

    Returns True on success, False on any exception.
    Used exclusively by the /ready readiness endpoint.
    Credentials and SQL parameters never appear in log output.
    """
    try:
        await session.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        # Log the exception type only — never the full URL or credentials.
        logger.warning(
            "Database connectivity check failed: %s: %s",
            type(exc).__name__,
            # Truncate message to avoid leaking query params or credentials
            str(exc)[:120],
        )
        return False


async def dispose_engine() -> None:
    """
    Dispose the engine and clear the module-level singletons.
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
