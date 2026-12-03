"""Helpers shared by the auth test modules (synthetic data only)."""

from __future__ import annotations

from app.core.security import hash_password
from app.modules.auth.http_security import CSRF_HEADER, REFRESH_COOKIE_NAME
from app.modules.departments.models import DEPARTMENT_SEED
from app.modules.users.models import User

STRONG_PASSWORD = "violet-harbour-lantern-2026"
ROADS_ID = DEPARTMENT_SEED[0][0]
WATER_ID = DEPARTMENT_SEED[1][0]
CSRF = {CSRF_HEADER: "1", "Origin": "http://localhost:5173"}


PORTAL_FOR_ROLE = {"citizen": "citizen", "official": "department", "supervisor": "department", "admin": "admin"}
_ROLE_BY_EMAIL: dict[str, str] = {}


def remember_role(email: str, role: str) -> None:
    _ROLE_BY_EMAIL[email] = role


async def create_user(factory, *, email, role="citizen", department_id=None, active=True, password=STRONG_PASSWORD):
    remember_role(email, role)
    async with factory() as session:
        user = User(
            email=email,
            password_hash=hash_password(password) if password else None,
            display_name=email.split("@")[0],
            role=role,
            department_id=department_id,
            is_active=active,
        )
        session.add(user)
        await session.commit()
        return user.id


async def login(client, email, password=STRONG_PASSWORD, portal=None):
    """Log in through the portal matching the user's role unless one is given."""
    portal = portal or PORTAL_FOR_ROLE[_ROLE_BY_EMAIL.get(email, "citizen")]
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password, "portal": portal})
    return response


def bearer(response) -> dict:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def refresh_cookie(response) -> str:
    return response.cookies.get(REFRESH_COOKIE_NAME)


async def do_refresh(client, cookie, headers=None):
    client.cookies.clear()
    return await client.post(
        "/api/v1/auth/refresh",
        headers=CSRF if headers is None else headers,
        cookies={REFRESH_COOKIE_NAME: cookie} if cookie else None,
    )
