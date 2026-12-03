"""Property-based tests (Hypothesis) for the authentication security invariants.

Each test names the design property it validates.
"""

from __future__ import annotations

import asyncio
import hashlib
import string
import uuid

import pytest
from hypothesis import HealthCheck, assume, given, settings, strategies as st
from pydantic import ValidationError

from app.core.logging import _redact
from app.core.security import generate_secure_token, hash_token
from app.modules.audit.service import sanitize_detail
from app.modules.auth.dependencies import AUTHORIZATION_MATRIX, ensure_department_scope
from app.modules.auth.jwt import decode_access_token, encode_access_token
from app.modules.auth.password_policy import _COMMON_PASSWORDS, validate_password
from app.modules.auth.tokens import (
    bind_credential_to_resource, generate_guest_credential, hash_guest_credential, verify_guest_credential,
)
from app.modules.users.models import ROLES, User
from app.modules.users.schemas import ProfileUpdate

pytestmark = pytest.mark.usefixtures("patched_env")
FAST = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
SLOW = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


# Property 1: Token generation enforces minimum entropy
@FAST
@given(st.integers(min_value=-4, max_value=96))
def test_property_token_entropy(nbytes):
    if nbytes < 32:
        with pytest.raises(ValueError):
            generate_secure_token(nbytes)
    else:
        token = generate_secure_token(nbytes)
        assert len(token) * 6 >= nbytes * 8 >= 256
        assert set(token) <= set(string.ascii_letters + string.digits + "-_")
    guest = generate_guest_credential()
    assert len(guest) >= 43


# Property 2: Hash determinism and format
@FAST
@given(st.text(max_size=200), st.text(max_size=200))
def test_property_hash_determinism(a, b):
    assert hash_token(a) == hash_token(a)
    assert len(hash_token(a)) == 64 and set(hash_token(a)) <= set("0123456789abcdef")
    if a != b:
        assert hash_token(a) != hash_token(b)


# Property 3: Guest credential resource binding
@FAST
@given(st.uuids(), st.uuids())
def test_property_guest_binding(resource_a, resource_b):
    assume(resource_a != resource_b)
    token = generate_guest_credential()
    stored = bind_credential_to_resource(hash_guest_credential(token), resource_a)
    assert verify_guest_credential(token, stored, resource_a)
    assert not verify_guest_credential(token, stored, resource_b)
    assert not verify_guest_credential(generate_guest_credential(), stored, resource_a)
    assert token not in stored


# Property 4: Registration never grants a non-citizen role
@FAST
@given(st.dictionaries(
    st.sampled_from(["role", "department_id", "is_active", "password_hash", "activation_pending"]),
    st.one_of(st.text(max_size=20), st.booleans(), st.none(), st.sampled_from(list(ROLES))),
    min_size=1,
))
def test_property_registration_payload_cannot_escalate(extra):
    from app.modules.auth.schemas import RegisterRequest

    payload = {"email": "a@example.com", "password": "x" * 16, "display_name": "A", "accept_terms": True, **extra}
    with pytest.raises(ValidationError):
        RegisterRequest(**payload)


# Property 5: Access token round trip and claim invariants
@FAST
@given(st.uuids(), st.sampled_from(list(ROLES)), st.one_of(st.none(), st.uuids()), st.uuids())
def test_property_access_token_round_trip(user_id, role, dept, sid):
    import jwt as pyjwt

    token = encode_access_token(user_id=user_id, role=role, department_id=dept, session_id=sid)
    claims = decode_access_token(token)
    assert (claims.user_id, claims.role, claims.department_id, claims.session_id) == (user_id, role, dept, sid)
    raw = pyjwt.decode(token, options={"verify_signature": False})
    assert not {"email", "password", "password_hash"} & set(raw)
    payload = {**raw}
    for forged in (pyjwt.encode(payload, key="", algorithm="none"),
                   pyjwt.encode(payload, key="x" * 40, algorithm="HS256"),
                   pyjwt.encode(payload, key="x" * 40, algorithm="HS512")):
        from app.core.exceptions import UnauthorizedError
        with pytest.raises(UnauthorizedError):
            decode_access_token(forged)


def _run(coro):
    return asyncio.run(coro)


async def _fresh_db():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base
    from app.modules import registry  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


# Property 6: Refresh rotation is single-use and reuse revokes the family
@SLOW
@given(st.lists(st.integers(min_value=0, max_value=6), min_size=1, max_size=8))
def test_property_refresh_rotation(choices):
    from app.core.exceptions import SessionInvalidError
    from app.modules.auth.service import AuthService

    async def scenario():
        engine, factory = await _fresh_db()
        try:
            async with factory() as db:
                user = User(email="p@example.com", password_hash=None, display_name="P", role="citizen")
                db.add(user)
                await db.flush()
                issued = await AuthService(db)._create_session(user)
                await db.commit()
            tokens, revoked = [issued.refresh_token], False
            for choice in choices:
                presented = tokens[min(choice, len(tokens) - 1)]
                is_latest = presented == tokens[-1]
                async with factory() as db:
                    try:
                        result = await AuthService(db).refresh(presented)
                        assert is_latest and not revoked, "only the latest unrevoked token may succeed"
                        tokens.append(result.refresh_token)
                    except SessionInvalidError:
                        assert revoked or not is_latest
                        revoked = True
            # After any replay, even the newest token is dead.
            if revoked:
                async with factory() as db:
                    with pytest.raises(SessionInvalidError):
                        await AuthService(db).refresh(tokens[-1])
        finally:
            await engine.dispose()

    _run(scenario())


# Property 7: Password policy predicate correctness
@FAST
@given(st.text(min_size=0, max_size=140), st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=12),
       st.text(max_size=30))
def test_property_password_policy(password, local, display_name):
    email = f"{local}@example.com"
    rules = validate_password(password, email=email, display_name=display_name)
    folded = password.casefold()
    expected = []
    if len(password) < 12:
        expected.append("too_short")
    if len(password) > 128:
        expected.append("too_long")
    if folded in {email.casefold(), local.casefold(), display_name.strip().casefold()} - {""}:
        expected.append("matches_identity")
    if folded in _COMMON_PASSWORDS:
        expected.append("common_password")
    assert rules == expected


def test_common_password_list_is_bundled():
    assert len(_COMMON_PASSWORDS) >= 1000
    assert validate_password(next(iter(_COMMON_PASSWORDS)).ljust(12, "x"))  # sanity: list loaded


# Property 8: New password cannot equal current password
@FAST
@given(st.text(min_size=12, max_size=64))
def test_property_new_password_differs(password):
    from unittest.mock import patch

    from app.core.exceptions import PasswordPolicyError
    from app.modules.auth.service import AuthService

    async def scenario():
        engine, factory = await _fresh_db()
        try:
            async with factory() as db:
                user = User(email="q@example.com", password_hash="stored", display_name="Q", role="citizen")
                db.add(user)
                await db.commit()
                with patch("app.modules.auth.service.verify_password", return_value=True):
                    with pytest.raises(PasswordPolicyError) as err:
                        await AuthService(db).change_password(
                            user=user, session_id=uuid.uuid4(), current_password=password,
                            new_password=password, client_ip="203.0.113.9")
                assert err.value.detail == ["same_as_current"]
        finally:
            await engine.dispose()

    _run(scenario())


# Property 9: Authorization matrix for every role / route group / department relation
@FAST
@given(st.sampled_from(list(ROLES)), st.sampled_from(sorted(AUTHORIZATION_MATRIX)),
       st.sampled_from(["same", "other", "none"]))
def test_property_authorization_matrix(role, group, relation):
    from app.core.exceptions import ForbiddenError, NotFoundError

    own = uuid.uuid4()
    user = User(email="r@example.com", display_name="R", role=role,
                department_id=own if role in ("official", "supervisor") else None)
    assert (role in AUTHORIZATION_MATRIX[group]) == (role == "admin" or group not in
                                                     ("admin_users", "admin_department_counts", "department_resources")
                                                     or (group == "department_resources" and role != "citizen"))
    resource = {"same": own, "other": uuid.uuid4(), "none": None}[relation]
    if role == "admin":
        ensure_department_scope(user, resource)
    elif role == "citizen":
        with pytest.raises(ForbiddenError):
            ensure_department_scope(user, resource)
    elif relation == "same":
        ensure_department_scope(user, resource)
    else:
        with pytest.raises(NotFoundError):
            ensure_department_scope(user, resource)


# Property 10: Profile self-update rejects disallowed fields
@FAST
@given(st.dictionaries(st.sampled_from(["email", "role", "department_id", "is_active", "password", "new_password"]),
                       st.one_of(st.text(max_size=10), st.booleans(), st.none()), min_size=1),
       st.booleans())
def test_property_profile_update_rejects_disallowed(extra, include_allowed):
    payload = {**({"display_name": "Kavi"} if include_allowed else {}), **extra}
    with pytest.raises(ValidationError):
        ProfileUpdate(**payload)


_SECRET_KEYS = ["password", "password_hash", "token", "activation_token", "activation_link", "refresh_token"]
_SAFE_KEYS = ["status", "count", "role", "category", "priority", "version", "outcome"]
_nested = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=10)),
    lambda children: st.one_of(
        st.lists(children, max_size=3),
        st.dictionaries(st.sampled_from(_SECRET_KEYS + _SAFE_KEYS), children, max_size=4),
    ),
    max_leaves=12,
)


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


# Property 11: Audit detail never contains secret fields
@FAST
@given(st.dictionaries(st.sampled_from(_SECRET_KEYS + _SAFE_KEYS), _nested, max_size=5))
def test_property_audit_detail_sanitized(detail):
    cleaned = sanitize_detail(detail)
    assert not set(_keys(cleaned)) & set(_SECRET_KEYS)
    for key in _SAFE_KEYS:
        if key in detail and not isinstance(detail[key], (dict, list)):
            assert cleaned[key] == detail[key]


# Property 12: Log redaction is recursive and selective
@FAST
@given(_nested)
def test_property_log_redaction(value):
    redacted = _redact({"payload": value})

    def check(original, result):
        if isinstance(original, dict):
            for key, item in original.items():
                if key in _SECRET_KEYS:
                    assert result[key] == "[REDACTED]"
                else:
                    check(item, result[key])
        elif isinstance(original, list):
            for a, b in zip(original, result):
                check(a, b)
        else:
            assert result == original

    check({"payload": value}, redacted)


# Property 13: Login throttle trips exactly at the threshold and resets on success
@SLOW
@given(st.integers(min_value=0, max_value=9))
def test_property_login_throttle(failures):
    from app.modules.auth import throttle

    async def scenario():
        engine, factory = await _fresh_db()
        try:
            async with factory() as db:
                for _ in range(failures):
                    await throttle.record_login_failure(db, "t@example.com", "198.51.100.7")
                await db.commit()
                blocked = await throttle.login_retry_after(db, "t@example.com", "198.51.100.7")
                assert (blocked is not None) == (failures >= 5)
                await throttle.reset_login(db, "t@example.com", "198.51.100.7")
                await db.commit()
                assert await throttle.login_retry_after(db, "t@example.com", "198.51.100.7") is None
                # Counters never contain the raw email or address.
                from sqlalchemy import select

                from app.modules.auth.models import RateLimitCounter
                keys = list(await db.scalars(select(RateLimitCounter.key_hash)))
                assert all("example.com" not in k and "198.51" not in k for k in keys)
        finally:
            await engine.dispose()

    _run(scenario())
