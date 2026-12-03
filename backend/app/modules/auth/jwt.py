"""Short-lived HS256 access tokens. Claims never include email or secrets."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.timeutil import utcnow

ALGORITHM = "HS256"
TOKEN_TYPE = "access"


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    role: str
    department_id: uuid.UUID | None
    session_id: uuid.UUID


def encode_access_token(
    *,
    user_id: uuid.UUID,
    role: str,
    department_id: uuid.UUID | None,
    session_id: uuid.UUID,
    ttl_seconds: int | None = None,
    now: datetime | None = None,
) -> str:
    settings = get_settings()
    issued = now or utcnow()
    ttl = ttl_seconds if ttl_seconds is not None else settings.ACCESS_TOKEN_TTL_SECONDS
    payload = {
        "sub": str(user_id),
        "role": role,
        "dept": str(department_id) if department_id else None,
        "sid": str(session_id),
        "typ": TOKEN_TYPE,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(seconds=ttl)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> AccessTokenClaims:
    """Raise UnauthorizedError for any invalid, expired or wrong-algorithm token."""
    try:
        payload = jwt.decode(
            token,
            get_settings().secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "sid", "exp", "iat", "role", "typ"]},
        )
        if payload.get("typ") != TOKEN_TYPE:
            raise ValueError("wrong token type")
        dept = payload.get("dept")
        return AccessTokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            role=str(payload["role"]),
            department_id=uuid.UUID(dept) if dept else None,
            session_id=uuid.UUID(payload["sid"]),
        )
    except (jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
        raise UnauthorizedError("Authentication is required.") from None
