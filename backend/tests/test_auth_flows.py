"""HTTP tests for registration, login, tokens, refresh rotation and logout."""

from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.modules.auth.jwt import encode_access_token
from app.modules.auth.models import AuthSession
from app.modules.users.models import User
from tests.auth_helpers import (
    CSRF, STRONG_PASSWORD, bearer, create_user, do_refresh, login, refresh_cookie,
)

REGISTER = "/api/v1/auth/register"


def _registration(email="citizen@example.com", **extra):
    return {"email": email, "password": STRONG_PASSWORD, "display_name": "Asha",
            "preferred_language": "en", "accept_terms": True, **extra}


# ---------------------------------------------------------------- registration

async def test_citizen_registration_creates_citizen(client, auth_db):
    response = await client.post(REGISTER, json=_registration())
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "citizen" and body["department_id"] is None
    assert "password" not in response.text and "argon2" not in response.text
    async with auth_db() as s:
        user = await s.scalar(select(User))
        assert user.password_hash.startswith("$argon2")
        assert user.password_hash != STRONG_PASSWORD
    assert "civicstein_refresh" not in response.headers.get("set-cookie", "")


async def test_registration_normalizes_email(client, auth_db):
    response = await client.post(REGISTER, json=_registration(email="  Mixed.Case@Example.COM "))
    assert response.json()["email"] == "mixed.case@example.com"


async def test_duplicate_email_is_generic(client, auth_db):
    await client.post(REGISTER, json=_registration())
    response = await client.post(REGISTER, json=_registration(email="CITIZEN@example.com"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "REGISTRATION_FAILED"
    assert "exist" not in response.json()["error"]["message"].lower()


@pytest.mark.parametrize("field,value", [
    ("role", "official"), ("role", "admin"), ("department_id", str(uuid.uuid4())), ("is_active", False),
])
async def test_public_registration_rejects_privileged_fields(client, auth_db, field, value):
    response = await client.post(REGISTER, json=_registration(**{field: value}))
    assert response.status_code == 422
    async with auth_db() as s:
        assert await s.scalar(select(User)) is None


async def test_registration_password_policy_returns_rule_codes(client, auth_db):
    response = await client.post(REGISTER, json={**_registration(), "password": "short"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "PASSWORD_POLICY_VIOLATION"
    assert error["detail"] == ["too_short"]
    assert "short" not in str(error["message"])


async def test_registration_requires_terms(client, auth_db):
    response = await client.post(REGISTER, json=_registration(accept_terms=False))
    assert response.status_code == 422


async def test_registration_rate_limited(client, auth_db):
    for i in range(10):
        await client.post(REGISTER, json=_registration(email=f"user{i}@example.com"))
    response = await client.post(REGISTER, json=_registration(email="extra@example.com"))
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1


# ---------------------------------------------------------------- login

async def test_valid_login_issues_tokens_and_cookie(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    response = await login(client, "citizen@example.com")
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    assert "refresh" not in body
    cookie = response.headers["set-cookie"].lower()
    assert "civicstein_refresh=" in cookie and "httponly" in cookie
    assert "path=/api/v1/auth" in cookie and "samesite=lax" in cookie
    assert response.headers["cache-control"] == "no-store"
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert set(claims) == {"sub", "role", "dept", "sid", "typ", "iat", "exp", "jti"}
    assert "citizen@example.com" not in str(claims)


@pytest.mark.parametrize("email,password", [
    ("citizen@example.com", "wrong-password-123456"), ("nobody@example.com", STRONG_PASSWORD),
])
async def test_invalid_login_is_generic(client, auth_db, email, password):
    await create_user(auth_db, email="citizen@example.com")
    response = await login(client, email, password)
    assert response.status_code == 401
    assert response.json()["error"] == {
        "code": "INVALID_CREDENTIALS", "message": "Invalid email or password.", "detail": None,
    }


async def test_disabled_account_cannot_log_in(client, auth_db):
    await create_user(auth_db, email="off@example.com", active=False)
    response = await login(client, "off@example.com")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_login_throttle_returns_429_with_retry_after(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    for _ in range(5):
        assert (await login(client, "citizen@example.com", "wrong-password-123456")).status_code == 401
    response = await login(client, "citizen@example.com")
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1


async def test_successful_login_resets_throttle(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    for _ in range(4):
        await login(client, "citizen@example.com", "wrong-password-123456")
    assert (await login(client, "citizen@example.com")).status_code == 200
    for _ in range(4):
        assert (await login(client, "citizen@example.com", "wrong-password-123456")).status_code == 401
    assert (await login(client, "citizen@example.com")).status_code == 200


# ---------------------------------------------------------------- access tokens

async def test_me_requires_valid_token(client, auth_db):
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    bad = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401


async def test_expired_token_rejected(client, auth_db):
    user_id = await create_user(auth_db, email="citizen@example.com")
    session_id = uuid.UUID(jwt.decode((await login(client, "citizen@example.com")).json()["access_token"],
                                      options={"verify_signature": False})["sid"])
    token = encode_access_token(user_id=user_id, role="citizen", department_id=None, session_id=session_id,
                                ttl_seconds=60, now=utcnow() - timedelta(hours=1))
    response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_alg_none_and_wrong_key_rejected(client, auth_db):
    user_id = await create_user(auth_db, email="citizen@example.com")
    claims = {"sub": str(user_id), "role": "admin", "dept": None, "sid": str(uuid.uuid4()),
              "typ": "access", "iat": 1, "exp": 4102444800}
    unsigned = jwt.encode(claims, key="", algorithm="none")
    forged = jwt.encode(claims, key="attacker-key-attacker-key-attacker", algorithm="HS256")
    for token in (unsigned, forged):
        response = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401


async def test_me_returns_profile(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    response = await client.get("/api/v1/auth/me", headers=bearer(await login(client, "citizen@example.com")))
    assert response.status_code == 200
    assert response.json()["email"] == "citizen@example.com"
    assert "password_hash" not in response.text


async def test_role_comes_from_database_not_token(client, auth_db):
    user_id = await create_user(auth_db, email="citizen@example.com")
    headers = bearer(await login(client, "citizen@example.com"))
    async with auth_db() as s:
        user = await s.get(User, user_id)
        user.is_active = False
        await s.commit()
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


# ---------------------------------------------------------------- refresh and logout

async def test_refresh_rotates_and_old_token_is_single_use(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    first = refresh_cookie(await login(client, "citizen@example.com"))
    rotated = await do_refresh(client, first)
    assert rotated.status_code == 200
    second = refresh_cookie(rotated)
    assert second and second != first
    assert (await do_refresh(client, second)).status_code == 200


async def test_refresh_reuse_revokes_family(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    first = refresh_cookie(await login(client, "citizen@example.com"))
    second = refresh_cookie(await do_refresh(client, first))
    replay = await do_refresh(client, first)
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "SESSION_INVALID"
    assert "max-age=0" in replay.headers["set-cookie"].lower() or "expires=" in replay.headers["set-cookie"].lower()
    # The legitimate latest token is revoked too.
    assert (await do_refresh(client, second)).status_code == 401
    async with auth_db() as s:
        session = await s.scalar(select(AuthSession))
        assert session.revoked_reason == "reuse_detected"


async def test_refresh_requires_csrf_header_and_allowed_origin(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    cookie = refresh_cookie(await login(client, "citizen@example.com"))
    no_header = await do_refresh(client, cookie, headers={"Origin": "http://localhost:5173"})
    assert no_header.status_code == 403 and no_header.json()["error"]["code"] == "CSRF_FAILED"
    evil = await do_refresh(client, cookie, headers={**CSRF, "Origin": "https://evil.example"})
    assert evil.status_code == 403 and evil.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"
    assert (await do_refresh(client, cookie)).status_code == 200


async def test_refresh_rejects_missing_or_garbage_cookie(client, auth_db):
    assert (await do_refresh(client, None)).status_code == 401
    assert (await do_refresh(client, "garbage")).status_code == 401
    assert (await do_refresh(client, f"{uuid.uuid4().hex}.forged")).status_code == 401


async def test_refresh_rejects_expired_session(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    cookie = refresh_cookie(await login(client, "citizen@example.com"))
    async with auth_db() as s:
        session = await s.scalar(select(AuthSession))
        session.refresh_expires_at = utcnow() - timedelta(seconds=1)
        await s.commit()
    assert (await do_refresh(client, cookie)).status_code == 401


async def test_logout_revokes_session_and_clears_cookie(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    response = await login(client, "citizen@example.com")
    cookie, headers = refresh_cookie(response), bearer(response)
    client.cookies.clear()
    out = await client.post("/api/v1/auth/logout", headers=CSRF, cookies={"civicstein_refresh": cookie})
    assert out.status_code == 204
    assert "civicstein_refresh" in out.headers["set-cookie"]
    assert (await do_refresh(client, cookie)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


async def test_logout_without_cookie_succeeds(client, auth_db):
    client.cookies.clear()
    assert (await client.post("/api/v1/auth/logout", headers=CSRF)).status_code == 204


# ---------------------------------------------------------------- password and profile

async def test_change_password_revokes_other_sessions(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    other = await login(client, "citizen@example.com")
    current = await login(client, "citizen@example.com")
    new_password = "quiet-meadow-compass-8841"
    response = await client.post("/api/v1/auth/change-password", headers=bearer(current), json={
        "current_password": STRONG_PASSWORD, "new_password": new_password})
    assert response.status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=bearer(other))).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=bearer(current))).status_code == 200
    assert (await login(client, "citizen@example.com", new_password)).status_code == 200


async def test_change_password_rejects_wrong_current_and_same_value(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    headers = bearer(await login(client, "citizen@example.com"))
    wrong = await client.post("/api/v1/auth/change-password", headers=headers, json={
        "current_password": "not-the-password-1234", "new_password": "quiet-meadow-compass-8841"})
    assert wrong.status_code == 401
    same = await client.post("/api/v1/auth/change-password", headers=headers, json={
        "current_password": STRONG_PASSWORD, "new_password": STRONG_PASSWORD})
    assert same.status_code == 422 and same.json()["error"]["detail"] == ["same_as_current"]


async def test_profile_update_allows_only_safe_fields(client, auth_db):
    await create_user(auth_db, email="citizen@example.com")
    headers = bearer(await login(client, "citizen@example.com"))
    ok = await client.patch("/api/v1/users/me", headers=headers, json={"display_name": "Kavi", "preferred_language": "ta"})
    assert ok.status_code == 200 and ok.json()["preferred_language"] == "ta"
    for payload in ({"role": "admin"}, {"email": "x@example.com"}, {"is_active": False}, {"department_id": None}):
        assert (await client.patch("/api/v1/users/me", headers=headers, json=payload)).status_code == 422
    async with auth_db() as s:
        user = await s.scalar(select(User))
        assert user.role == "citizen" and user.email == "citizen@example.com"


async def test_auth_secrets_never_logged(client, auth_db, capsys):
    await create_user(auth_db, email="citizen@example.com")
    response = await login(client, "citizen@example.com")
    await do_refresh(client, refresh_cookie(response))
    await login(client, "citizen@example.com", "wrong-password-123456")
    output = capsys.readouterr()
    logged = output.out + output.err
    assert STRONG_PASSWORD not in logged
    assert response.json()["access_token"] not in logged
    assert refresh_cookie(response) not in logged
    assert "citizen@example.com" not in logged
