"""Portal-specific login: the backend issues sessions only to the portal's roles."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.modules.auth.models import AuthSession, RateLimitCounter
from tests.auth_helpers import ROADS_ID, create_user, login

ROLE_DEPARTMENT = {"citizen": None, "official": ROADS_ID, "supervisor": ROADS_ID, "admin": None}
ACCEPTS = {"citizen": {"citizen"}, "department": {"official", "supervisor"}, "admin": {"admin"}}


@pytest.mark.parametrize("portal", ["citizen", "department", "admin"])
@pytest.mark.parametrize("role", ["citizen", "official", "supervisor", "admin"])
async def test_portal_accepts_only_its_roles(client, auth_db, role, portal):
    email = f"{role}-{portal}@example.org"
    await create_user(auth_db, email=email, role=role, department_id=ROLE_DEPARTMENT[role])
    response = await login(client, email, portal=portal)
    async with auth_db() as s:
        sessions = await s.scalar(select(func.count()).select_from(AuthSession))
    if role in ACCEPTS[portal]:
        assert response.status_code == 200
        assert response.json()["user"]["role"] == role
        assert sessions == 1
    else:
        # Same generic error as a wrong password: no role disclosure, no session, no cookie.
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
        assert response.json()["error"]["message"] == "Invalid email or password."
        assert "civicstein_refresh" not in response.headers.get("set-cookie", "")
        assert sessions == 0


async def test_login_without_portal_defaults_to_citizen(client, auth_db):
    await create_user(auth_db, email="admin@example.org", role="admin")
    response = await client.post("/api/v1/auth/login", json={"email": "admin@example.org", "password": "violet-harbour-lantern-2026"})
    assert response.status_code == 401


async def test_unknown_portal_rejected(client, auth_db):
    response = await client.post("/api/v1/auth/login", json={"email": "a@example.org", "password": "x", "portal": "superuser"})
    assert response.status_code == 422


async def test_wrong_portal_counts_as_failed_attempt(client, auth_db):
    await create_user(auth_db, email="admin@example.org", role="admin")
    await login(client, "admin@example.org", portal="citizen")
    async with auth_db() as s:
        assert await s.scalar(select(func.count()).select_from(RateLimitCounter)) == 2
