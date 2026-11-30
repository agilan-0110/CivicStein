"""Verify Alembic URL resolution through the real offline runner."""

from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core.config import get_settings

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("explicit", [False, True])
def test_offline_migration_with_encoded_password(monkeypatch, explicit):
    import sqlalchemy

    fallback = "postgresql+asyncpg://test:p%40ss%25@localhost:5432/fallback"
    override = "postgresql+psycopg://test:other%3A%25@localhost:5432/explicit"
    monkeypatch.setenv("DATABASE_URL", fallback)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", override if explicit else "")
    engine = Mock(side_effect=AssertionError("Offline migrations must not create an engine"))
    monkeypatch.setattr(sqlalchemy, "engine_from_config", engine)
    output = StringIO()
    config = Config(str(BACKEND / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    get_settings.cache_clear()
    try:
        command.upgrade(config, "head", sql=True)
    finally:
        get_settings.cache_clear()

    resolved = config.get_main_option("sqlalchemy.url")
    expected = override if explicit else fallback.replace("+asyncpg", "+psycopg", 1)
    assert resolved == expected
    assert make_url(resolved).password == ("other:%" if explicit else "p@ss%")
    engine.assert_not_called()
    sql = output.getvalue()
    assert "CREATE TABLE alembic_version" in sql
    assert "VALUES ('0001')" in sql
    assert "COMMIT;" in sql
    assert "p%40ss" not in sql and "other%3A" not in sql
