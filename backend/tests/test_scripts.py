"""Bootstrap and migration-verification script tests (isolated SQLite)."""

from __future__ import annotations

from sqlalchemy import select

from app.modules.audit.models import AuditLog
from app.modules.users.models import User
from scripts import bootstrap_admin, verify_migration
from tests.auth_helpers import STRONG_PASSWORD


async def test_bootstrap_admin_flow(auth_db, capsys):
    assert await bootstrap_admin.run("admin@example.org", STRONG_PASSWORD, "Admin", auth_db) == 0
    assert await bootstrap_admin.run("admin@example.org", "another-strong-pass-77", "Admin", auth_db) == 0
    output = capsys.readouterr().out
    assert "created" in output and "No changes" in output
    assert STRONG_PASSWORD not in output and "argon2" not in output
    async with auth_db() as s:
        users = list(await s.scalars(select(User)))
        assert len(users) == 1 and users[0].role == "admin" and users[0].department_id is None
        audit = await s.scalar(select(AuditLog))
        assert audit.action_code == "admin.bootstrapped" and audit.actor_type == "system"


async def test_bootstrap_rejects_weak_password(auth_db, capsys):
    assert await bootstrap_admin.run("admin@example.org", "short", "Admin", auth_db) == 2
    assert "too_short" in capsys.readouterr().out
    async with auth_db() as s:
        assert await s.scalar(select(User)) is None


def test_bootstrap_rejects_invalid_email():
    assert bootstrap_admin.main(["--email", "not-an-email"]) == 2


def test_verify_migration_requires_opt_in(monkeypatch, capsys):
    monkeypatch.delenv("CIVICSTEIN_VERIFY_LIVE", raising=False)
    assert verify_migration.main([]) == 0
    assert "not requested" in capsys.readouterr().out


def test_verify_migration_stops_without_configuration(monkeypatch, capsys):
    from app.core import config
    from app.core.exceptions import ConfigurationError

    def broken():
        raise ConfigurationError("bad")

    monkeypatch.setattr(config, "get_settings", broken)
    assert verify_migration.main(["--live"]) == 2
    assert "nothing was run" in capsys.readouterr().out
