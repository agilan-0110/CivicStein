"""Browser session protections for the refresh cookie.

Strategy:
- The access token lives only in browser memory and is sent as a Bearer header.
- The refresh token lives only in an HttpOnly cookie scoped to /api/v1/auth.
- Cookie-authenticated endpoints (refresh, logout) require the custom header
  X-CivicStein-CSRF and, when present, an allow-listed Origin. A cross-site
  page cannot send a custom header without a CORS preflight, and CORS only
  allows the configured frontend origins.
- Auth, users and admin responses are marked Cache-Control: no-store.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request, Response

from app.core.config import get_settings
from app.core.exceptions import CsrfFailedError, OriginNotAllowedError

REFRESH_COOKIE_NAME = "civicstein_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
CSRF_HEADER = "X-CivicStein-CSRF"
NO_STORE_PREFIXES = ("/api/v1/auth", "/api/v1/users", "/api/v1/admin")


def set_refresh_cookie(response: Response, token: str, *, ttl_limit: int | None = None) -> None:
    settings = get_settings()
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        token,
        max_age=min(ttl_limit, settings.REFRESH_TOKEN_TTL_SECONDS) if ttl_limit else settings.REFRESH_TOKEN_TTL_SECONDS,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,  # type: ignore[arg-type]
    )


def clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,  # type: ignore[arg-type]
    )


def verify_cookie_request(request: Request) -> None:
    """CSRF and Origin checks for endpoints authenticated by the refresh cookie."""
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().allowed_origins_list:
        raise OriginNotAllowedError()
    if request.headers.get(CSRF_HEADER) != "1":
        raise CsrfFailedError()


def client_ip(request: Request) -> str:
    # Behind Render's proxy, run uvicorn with --proxy-headers so this is the
    # real client address rather than the proxy.
    return request.client.host if request.client else "unknown"


class NoStoreMiddleware:
    """Pure ASGI middleware adding Cache-Control: no-store to private API paths."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(NO_STORE_PREFIXES):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", [])
                    if k.lower() not in (b"cache-control", b"pragma")
                ]
                headers += [(b"cache-control", b"no-store"), (b"pragma", b"no-cache")]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_no_store)
