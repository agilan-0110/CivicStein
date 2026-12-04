from datetime import timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.security import hash_token
from app.core.timeutil import utcnow
from app.modules.auth.jwt import decode_access_token
from app.modules.auth.models import AuthSession
from tests.auth_helpers import CSRF, ROADS_ID, WATER_ID, bearer, create_user, login, refresh_cookie

PATH = "/api/v1/auth/sandbox-login"
ME = "/api/v1/auth/me"
REFRESH = "/api/v1/auth/refresh"
ACCOUNTS = [
    ("citizen", "citizen", None),
    ("roads", "official", ROADS_ID),
    ("water", "official", WATER_ID),
    ("supervisor", "supervisor", ROADS_ID),
    ("admin", "admin", None),
]


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("PUBLIC_SANDBOX_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def launch(client, role):
    return await client.post(PATH, headers=CSRF, json={"role": role})


async def test_five_sandbox_roles_and_safe_switching(client, auth_db, enabled):
    previous = None
    for key, role, department in ACCOUNTS:
        email = f"judge.{key}@example.com"
        await create_user(auth_db, email=email, role=role, department_id=department)
        response = await launch(client, key)
        assert response.status_code == 200
        assert response.json()["sandbox"] is True
        assert response.headers["cache-control"] == "no-store"
        assert refresh_cookie(response)
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "Max-Age=3600" in response.headers["set-cookie"]
        me = (await client.get(ME, headers=bearer(response))).json()
        assert (me["email"], me["role"], me["department_id"]) == (email, role, str(department) if department else None)
        assert (await client.get("/api/v1/admin/users", headers=bearer(response))).status_code == (
            200 if key == "admin" else 403
        )
        if previous:
            assert (await client.get(ME, headers=bearer(previous))).status_code == 401
            old_id = decode_access_token(previous.json()["access_token"]).session_id
            stale = await client.post(REFRESH, headers={**CSRF, "X-CivicStein-Session": str(old_id)})
            assert stale.status_code == 409
            assert "set-cookie" not in stale.headers
        previous = response
    refreshed = await client.post(REFRESH, headers=CSRF)
    assert refreshed.status_code == 200
    assert refreshed.json()["sandbox"] is True
    assert refreshed.json()["user"]["email"] == "judge.admin@example.com"


async def test_sandbox_admin_cannot_write_but_manual_admin_can(client, auth_db, enabled):
    admin_id = await create_user(auth_db, email="judge.admin@example.com", role="admin")
    sandbox = await launch(client, "admin")
    headers = bearer(sandbox)
    for method, path in [
        ("POST", "/auth/change-password"),
        ("POST", "/auth/activate"),
        ("POST", "/admin/users"),
        ("POST", f"/admin/users/{admin_id}/reissue-activation"),
        ("POST", f"/admin/users/{admin_id}/deactivate"),
        ("PATCH", f"/admin/users/{admin_id}"),
        ("PATCH", "/users/me"),
        ("POST", "/incidents/INC-2026-5V6EKXAV/close"),
        ("POST", "/incidents/INC-2026-5V6EKXAV/intelligence/generate"),
        ("POST", "/tasks/TSK-2026-4SXAMEHV/assign"),
        ("POST", "/tasks/TSK-2026-GGCUJZ6Q/cancel"),
        ("POST", "/complaints"),
    ]:
        response = await client.request(method, "/api/v1" + path, json={}, headers=headers)
        assert response.status_code == 403, (method, path, response.text)
        assert "read-only" in response.json()["error"]["message"]
    assert (await client.delete(f"/api/v1/admin/users/{admin_id}", headers=headers)).status_code == 405
    manual = await login(client, "judge.admin@example.com")
    assert manual.status_code == 200
    assert manual.json()["sandbox"] is False
    update = await client.patch("/api/v1/users/me", json={"display_name": "Manual administrator"}, headers=bearer(manual))
    assert update.status_code == 200


async def test_mismatched_and_inactive_accounts_and_ip_limit(client, auth_db, enabled):
    await create_user(auth_db, email="judge.roads@example.com", role="official", department_id=WATER_ID)
    await create_user(auth_db, email="judge.admin@example.com", role="admin", active=False)
    assert (await launch(client, "someone@example.com")).status_code == 422
    assert (await client.post(PATH, json={"role": "roads"})).status_code == 403
    for i in range(15):
        assert (await launch(client, "roads" if i % 2 else "admin")).status_code == 401
    limited = await launch(client, "admin")
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) > 0


async def test_sandbox_expiration_and_separate_credentials(client, auth_db, enabled):
    await create_user(auth_db, email="judge.admin@example.com", role="admin")
    response = await launch(client, "admin")
    token = response.json()["access_token"]
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    claims = decode_access_token(token)
    assert claims.is_sandbox
    async with auth_db() as db:
        session = await db.get(AuthSession, claims.session_id)
        assert session.is_sandbox
        assert session.current_token_hash != hash_token(refresh_cookie(response).split(".", 1)[1])
        assert session.expires_at - session.created_at <= timedelta(hours=1)
        session.expires_at = utcnow() - timedelta(seconds=1)
        await db.commit()
    assert (await client.get(ME, headers=bearer(response))).status_code == 401
    assert (await client.post(REFRESH, headers=CSRF)).status_code == 401


async def test_sandbox_defaults_to_disabled(client, auth_db):
    await create_user(auth_db, email="judge.citizen@example.com")
    assert (await launch(client, "citizen")).status_code == 404
