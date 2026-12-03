"""Administrator provisioning, activation, authorization and audit tests."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from fastapi import Depends
from sqlalchemy import func, select

from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import CurrentUser, ensure_department_scope, get_current_user
from app.modules.users.models import User
from tests.auth_helpers import ROADS_ID, STRONG_PASSWORD, WATER_ID, bearer, create_user, login, remember_role

ADMIN_USERS = "/api/v1/admin/users"


async def _admin_headers(client, auth_db):
    await create_user(auth_db, email="admin@example.org", role="admin")
    return bearer(await login(client, "admin@example.org"))


async def _audit_codes(auth_db) -> list[str]:
    async with auth_db() as s:
        return list(await s.scalars(select(AuditLog.action_code).order_by(AuditLog.occurred_at)))


async def test_admin_provisions_official_and_activation_works(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    created = await client.post(ADMIN_USERS, headers=headers, json={
        "email": "Official@Example.org", "display_name": "Field Officer",
        "role": "official", "department_id": str(ROADS_ID)})
    assert created.status_code == 201
    body = created.json()
    assert body["user"]["is_active"] is False and body["user"]["activation_pending"] is True
    link = body["activation_link"]
    assert "/activate#token=" in link and "?" not in link
    token = link.split("#token=", 1)[1]
    assert len(token) >= 43

    # Not usable before activation.
    remember_role("official@example.org", "official")
    assert (await login(client, "official@example.org")).status_code == 401
    activated = await client.post("/api/v1/auth/activate", json={"token": token, "password": STRONG_PASSWORD})
    assert activated.status_code == 200
    assert activated.json() == {"portal": "department"}
    me = await client.get("/api/v1/auth/me", headers=bearer(await login(client, "official@example.org")))
    assert me.json()["role"] == "official" and me.json()["department_name"] == "Roads"

    # Single use.
    again = await client.post("/api/v1/auth/activate", json={"token": token, "password": "another-good-pass-991"})
    assert again.status_code == 400 and again.json()["error"]["code"] == "ACTIVATION_INVALID"
    async with auth_db() as s:
        hashes = " ".join(str(v) for v in await s.scalars(select(AuditLog.detail)))
    assert token not in hashes
    assert await _audit_codes(auth_db) == ["user.provisioned", "user.activated"]


async def test_activation_rejects_unknown_and_reissued_tokens(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    created = (await client.post(ADMIN_USERS, headers=headers, json={
        "email": "sup@example.org", "display_name": "Sup", "role": "supervisor",
        "department_id": str(WATER_ID)})).json()
    old = created["activation_link"].split("#token=")[1]
    reissued = await client.post(f"{ADMIN_USERS}/{created['user']['id']}/reissue-activation", headers=headers)
    assert reissued.status_code == 200
    new = reissued.json()["activation_link"].split("#token=")[1]
    for bad in (old, "unknown-token"):
        response = await client.post("/api/v1/auth/activate", json={"token": bad, "password": STRONG_PASSWORD})
        assert response.status_code == 400
    activated = await client.post("/api/v1/auth/activate", json={"token": new, "password": STRONG_PASSWORD})
    assert activated.status_code == 200 and activated.json() == {"portal": "department"}


async def test_activated_admin_is_sent_to_admin_portal(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    created = (await client.post(ADMIN_USERS, headers=headers, json={
        "email": "second-admin@example.org", "display_name": "Second Admin", "role": "admin"})).json()
    token = created["activation_link"].split("#token=")[1]
    activated = await client.post("/api/v1/auth/activate", json={"token": token, "password": STRONG_PASSWORD})
    assert activated.status_code == 200 and activated.json() == {"portal": "admin"}
    assert token not in activated.text


@pytest.mark.parametrize("payload", [
    {"role": "official"},  # missing department
    {"role": "admin", "department_id": str(ROADS_ID)},
    {"role": "official", "department_id": str(uuid.uuid4())},
    {"role": "citizen"},
])
async def test_provisioning_enforces_role_department_rule(client, auth_db, payload):
    headers = await _admin_headers(client, auth_db)
    response = await client.post(ADMIN_USERS, headers=headers, json={
        "email": "x@example.org", "display_name": "X", **payload})
    assert response.status_code == 422


@pytest.mark.parametrize("role,dept", [("citizen", None), ("official", ROADS_ID), ("supervisor", WATER_ID)])
async def test_non_admins_get_403_on_admin_routes(client, auth_db, role, dept):
    admin_id = await create_user(auth_db, email="admin@example.org", role="admin")
    await create_user(auth_db, email="u@example.org", role=role, department_id=dept)
    headers = bearer(await login(client, "u@example.org"))
    for method, path in [("get", ADMIN_USERS), ("get", f"{ADMIN_USERS}/{admin_id}"),
                         ("post", f"{ADMIN_USERS}/{admin_id}/deactivate")]:
        response = await getattr(client, method)(path, headers=headers)
        assert response.status_code == 403, path
    create = await client.post(ADMIN_USERS, headers=headers, json={
        "email": "evil@example.org", "display_name": "E", "role": "admin"})
    assert create.status_code == 403
    async with auth_db() as s:
        assert await s.scalar(select(func.count()).select_from(User)) == 2


async def test_admin_cannot_deactivate_self_or_last_admin(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    async with auth_db() as s:
        admin_id = (await s.scalar(select(User))).id
    response = await client.post(f"{ADMIN_USERS}/{admin_id}/deactivate", headers=headers)
    assert response.status_code == 409


async def test_deactivation_revokes_access_and_is_audited(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    target = await create_user(auth_db, email="off@example.org", role="official", department_id=ROADS_ID)
    target_headers = bearer(await login(client, "off@example.org"))
    assert (await client.post(f"{ADMIN_USERS}/{target}/deactivate", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=target_headers)).status_code == 401
    assert (await login(client, "off@example.org")).status_code == 401
    assert (await client.post(f"{ADMIN_USERS}/{target}/reactivate", headers=headers)).status_code == 200
    assert (await login(client, "off@example.org")).status_code == 200
    assert await _audit_codes(auth_db) == ["user.deactivated", "user.reactivated"]


async def test_role_change_revokes_sessions(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    target = await create_user(auth_db, email="off@example.org", role="official", department_id=ROADS_ID)
    target_headers = bearer(await login(client, "off@example.org"))
    response = await client.patch(f"{ADMIN_USERS}/{target}", headers=headers,
                                  json={"role": "supervisor", "department_id": str(WATER_ID)})
    assert response.status_code == 200 and response.json()["department_name"] == "Water Supply"
    assert (await client.get("/api/v1/auth/me", headers=target_headers)).status_code == 401


async def test_audit_failure_rolls_back_privileged_action(app, client, auth_db):
    from httpx import ASGITransport, AsyncClient

    headers = await _admin_headers(client, auth_db)
    target = await create_user(auth_db, email="off@example.org", role="official", department_id=ROADS_ID)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as safe_client:
        with patch("app.modules.users.service.audit.record", side_effect=RuntimeError("audit store down")):
            response = await safe_client.post(f"{ADMIN_USERS}/{target}/deactivate", headers=headers)
    assert response.status_code == 500
    assert "audit store down" not in response.text
    async with auth_db() as s:
        assert (await s.get(User, target)).is_active is True


async def test_admin_user_list_filters_and_hides_hashes(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    await create_user(auth_db, email="off@example.org", role="official", department_id=ROADS_ID)
    await create_user(auth_db, email="cit@example.com")
    response = await client.get(ADMIN_USERS, headers=headers, params={"role": "official"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1 and body["items"][0]["email"] == "off@example.org"
    assert "argon2" not in response.text and "password" not in response.text
    assert (await client.get(ADMIN_USERS, headers=headers, params={"page_size": 101})).status_code == 422


async def test_departments_listing(client, auth_db):
    headers = await _admin_headers(client, auth_db)
    admin_view = (await client.get("/api/v1/admin/departments", headers=headers)).json()
    assert [d["name"] for d in admin_view] == ["Drainage", "Electricity", "Roads", "Streetlights", "Water Supply"]
    assert all(d["user_count"] is not None for d in admin_view)
    await create_user(auth_db, email="cit@example.com")
    citizen_view = (await client.get("/api/v1/admin/departments",
                                     headers=bearer(await login(client, "cit@example.com")))).json()
    assert all(d["user_count"] is None for d in citizen_view)


async def test_cross_department_access_is_denied(app, client, auth_db):
    """Department-scoped resources from another department respond 404."""

    @app.get("/test/departments/{department_id}/resource", include_in_schema=False)
    async def _scoped(department_id: uuid.UUID, current: CurrentUser = Depends(get_current_user)):
        ensure_department_scope(current.user, department_id)
        return {"ok": True}

    await create_user(auth_db, email="roads@example.org", role="official", department_id=ROADS_ID)
    await create_user(auth_db, email="admin@example.org", role="admin")
    await create_user(auth_db, email="cit@example.com")
    official = bearer(await login(client, "roads@example.org"))
    admin = bearer(await login(client, "admin@example.org"))
    citizen = bearer(await login(client, "cit@example.com"))
    own, other = f"/test/departments/{ROADS_ID}/resource", f"/test/departments/{WATER_ID}/resource"
    assert (await client.get(own, headers=official)).status_code == 200
    assert (await client.get(other, headers=official)).status_code == 404
    assert (await client.get(other, headers=admin)).status_code == 200
    assert (await client.get(own, headers=citizen)).status_code == 403
