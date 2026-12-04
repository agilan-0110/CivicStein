"""Server-side authentication and authorization.

Role and department always come from the database row, never from the
token, so role changes and deactivation take effect immediately."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.config import get_settings
from app.core.timeutil import as_utc, utcnow
from app.modules.auth.jwt import decode_access_token
from app.modules.auth.repository import SessionRepository
from app.modules.auth.service import is_sandbox_account
from app.modules.auth.tokens import extract_guest_credential_from_header
from app.modules.users.models import DEPARTMENT_ROLES, ROLES, User
from app.modules.users.repository import UserRepository

ALL_ROLES = frozenset(ROLES)
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_SESSION_ENDPOINTS = frozenset({
    "/api/v1/auth/sandbox-login", "/api/v1/auth/refresh", "/api/v1/auth/logout", "/api/v1/auth/login",
})


async def enforce_sandbox_read_only(request: Request) -> None:
    """Default-deny writes for signed sandbox credentials, including mixed guest routes."""
    if request.method in _READ_METHODS or request.url.path.rstrip("/") in _SESSION_ENDPOINTS:
        return
    token = extract_guest_credential_from_header(request.headers.get("authorization"))
    if not token:
        return
    try:
        claims = decode_access_token(token)
    except UnauthorizedError:
        return  # An unauthenticated request still goes through the route's own policy.
    if claims.is_sandbox:
        raise ForbiddenError("Public sandbox sessions are read-only.")

# Declarative authorization matrix. Routers and tests both read this table.
AUTHORIZATION_MATRIX: dict[str, frozenset[str]] = {
    "auth_me": ALL_ROLES,
    "users_me": ALL_ROLES,
    "departments_read": ALL_ROLES,
    "admin_users": frozenset({"admin"}),
    "admin_department_counts": frozenset({"admin"}),
    # Department-scoped staff resources (tasks, incidents) arrive in later specs.
    "department_resources": frozenset({"official", "supervisor", "admin"}),
}


@dataclass(frozen=True)
class CurrentUser:
    user: User
    session_id: uuid.UUID


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> CurrentUser:
    token = extract_guest_credential_from_header(request.headers.get("authorization"))
    if token is None:
        raise UnauthorizedError("Authentication is required.")
    claims = decode_access_token(token)
    session = await SessionRepository(db).get(claims.session_id)
    if (
        session is None
        or session.user_id != claims.user_id
        or session.is_sandbox != claims.is_sandbox
        or session.revoked_at is not None
        or as_utc(session.expires_at) <= utcnow()
    ):
        raise UnauthorizedError("Authentication is required.")
    user = await UserRepository(db).get(claims.user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("Authentication is required.")
    if session.is_sandbox:
        if not get_settings().PUBLIC_SANDBOX_ENABLED or not is_sandbox_account(user):
            raise UnauthorizedError("Authentication is required.")
        if request.method not in _READ_METHODS:
            raise ForbiddenError("Public sandbox sessions are read-only.")
    return CurrentUser(user=user, session_id=session.id)


def require_route_group(group: str) -> Callable:
    allowed = AUTHORIZATION_MATRIX[group]

    async def dependency(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current.user.role not in allowed:
            raise ForbiddenError()
        return current

    return dependency


def require_roles(*roles: str) -> Callable:
    allowed = frozenset(roles)

    async def dependency(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if current.user.role not in allowed:
            raise ForbiddenError()
        return current

    return dependency


def ensure_department_scope(user: User, resource_department_id: uuid.UUID | None) -> None:
    """Administrators see every department. Officials and supervisors only
    see their own; other departments' resources look like they do not exist (404)."""
    if user.role == "admin":
        return
    if user.role in DEPARTMENT_ROLES and user.department_id is not None and user.department_id == resource_department_id:
        return
    if user.role in DEPARTMENT_ROLES:
        raise NotFoundError()
    raise ForbiddenError()
