"""Database tests with no network activity."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.pool import NullPool

from app.core import database


async def test_probe_uses_select_one():
    session = AsyncMock()
    assert await database.check_database_connection(session) is True
    assert str(session.execute.await_args.args[0]) == "SELECT 1"


async def test_probe_timeout_cancels_query(monkeypatch):
    query_cancelled = asyncio.Event()

    async def wait_for_query(statement):
        try:
            await asyncio.Event().wait()
        finally:
            query_cancelled.set()

    assert database._READINESS_TIMEOUT == 5
    monkeypatch.setattr(database, "_READINESS_TIMEOUT", 0.01)
    session = AsyncMock()
    session.execute.side_effect = wait_for_query
    assert await database.check_database_connection(session) is False
    assert query_cancelled.is_set()


async def test_probe_failure_logs_only_type(monkeypatch):
    warning = Mock()
    monkeypatch.setattr(database.logger, "warning", warning)
    session = AsyncMock()
    session.execute.side_effect = RuntimeError("synthetic-private-db-password")
    assert await database.check_database_connection(session) is False
    warning.assert_called_once_with("Database connectivity check failed: %s", "RuntimeError")


@pytest.mark.parametrize("pool_size", [0, 2])
def test_engine_options_are_safe(monkeypatch, pool_size):
    from app.core.config import get_settings

    monkeypatch.setenv("DB_POOL_SIZE", str(pool_size))
    get_settings.cache_clear()
    engine_factory = Mock()
    monkeypatch.setattr(database, "create_async_engine", engine_factory)
    try:
        database._make_engine()
    finally:
        get_settings.cache_clear()

    options = engine_factory.call_args.kwargs
    assert options["hide_parameters"] is True
    assert options["connect_args"]["timeout"] == 5
    assert options["connect_args"]["command_timeout"] == 30
    if pool_size:
        assert options["pool_pre_ping"] is True
        assert options["pool_size"] == pool_size
    else:
        assert options["poolclass"] is NullPool
        assert {"pool_size", "max_overflow", "pool_timeout"}.isdisjoint(options)
