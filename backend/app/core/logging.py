"""
Structured JSON logging for CivicStein.

Every log record is serialized to a JSON object with:
  timestamp, level, logger, message, request_id

SECURITY — the following field names must NEVER appear in log records with
real values. If code passes any of these as extra fields to the logger,
the JsonFormatter will replace the value with "[REDACTED]":
  password, token, secret, key, audio_path, location

RequestIDMiddleware injects a UUID4 request_id per HTTP request and
exposes it in the X-Request-ID response header.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

# ------------------------------------------------------------------ #
# Context variable for per-request correlation ID
# ------------------------------------------------------------------ #

_REQUEST_ID_VAR: ContextVar[str] = ContextVar("request_id", default="")

# Field names whose values must be redacted from log output.
_SENSITIVE_FIELDS = (
    "password", "token", "secret", "key", "credential", "authorization",
    "cookie", "audio", "location", "latitude", "longitude", "coordinate",
    "evidence", "storage_path", "object_path", "signed_url", "email",
    "phone", "address", "full_name", "first_name", "last_name", "username",
    "request_body", "request_headers", "request_data", "query_string", "database_url",
    "activation_link", "csrf", "session_secret",
)


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            normalized = key.casefold().replace("-", "_")
            sensitive = normalized == "name" or any(
                field.replace("_", "") in normalized.replace("_", "")
                for field in _SENSITIVE_FIELDS
            )
            cleaned[key] = "[REDACTED]" if sensitive else _redact(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return "[REDACTED]"


def get_request_id() -> str:
    """Return the current request's correlation ID, or empty string outside a request."""
    return _REQUEST_ID_VAR.get()


def set_request_id(value: str) -> None:
    """Set the current request's correlation ID in the context variable."""
    _REQUEST_ID_VAR.set(value)


# ------------------------------------------------------------------ #
# JSON formatter
# ------------------------------------------------------------------ #


class JsonFormatter(logging.Formatter):
    """
    Format log records as single-line JSON objects parseable by Render's
    log aggregator and standard log analysis tools.
    """

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        # Base fields
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": "Exception reported" if record.exc_info else record.getMessage(),
            "request_id": get_request_id() or None,
        }

        if record.exc_info and record.exc_info[0] is not None:
            entry["exception_type"] = record.exc_info[0].__name__

        # Merge any extra fields, redacting sensitive ones
        skip = {
            "msg", "args", "levelname", "levelno", "pathname", "filename",
            "module", "exc_info", "exc_text", "stack_info", "lineno",
            "funcName", "created", "msecs", "relativeCreated", "thread",
            "threadName", "processName", "process", "name", "message",
        }
        try:
            extra = {
                key: value for key, value in record.__dict__.items()
                if not key.startswith("_") and key not in skip and key not in entry
            }
            entry.update(_redact(extra))
            return json.dumps(entry)
        except Exception:  # pragma: no cover
            return json.dumps({"level": "ERROR", "message": "log serialization failed"})


# ------------------------------------------------------------------ #
# Logging setup
# ------------------------------------------------------------------ #


def setup_logging(level: str = "INFO") -> None:
    """
    Configure the root logger with JsonFormatter and suppress noisy
    third-party loggers.

    Call once at application startup before creating the FastAPI app.
    """
    root = logging.getLogger()
    root.setLevel(level.upper())

    # Remove any existing handlers (e.g. uvicorn defaults)
    for handler in root.handlers[:]:
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)

    # Replace uvicorn's own loggers with our formatter
    # Database driver debug output includes raw SQL parameters (hashes,
    # emails); keep it out of logs at every application log level.
    for name in ("sqlalchemy.engine", "aiosqlite", "asyncpg", "psycopg"):
        logging.getLogger(name).setLevel(logging.WARNING)

    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = [handler]
        uv_logger.propagate = False

    # Uvicorn access records include the raw URL path and query string.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging initialised", extra={"log_level": level.upper()}
    )


# ------------------------------------------------------------------ #
# Request ID middleware — pure ASGI implementation
# ------------------------------------------------------------------ #
# We use a pure ASGI middleware (not Starlette's BaseHTTPMiddleware) to
# avoid the ExceptionGroup wrapping that BaseHTTPMiddleware introduces in
# anyio 4.x. The pure ASGI form does not intercept exceptions, so FastAPI's
# own exception handlers work correctly for all error types.


class RequestIDMiddleware:
    """
    Pure ASGI middleware that injects a UUID4 request_id into each request's
    context variable and appends it as the X-Request-ID response header.

    Does not use BaseHTTPMiddleware, which wraps exceptions in an ExceptionGroup
    under anyio 4.x and prevents FastAPI's exception handlers from firing.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(
        self,
        scope: dict,
        receive: Callable,
        send: Callable,
    ) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        token = _REQUEST_ID_VAR.set(request_id)

        async def send_with_header(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (key, value) for key, value in message.get("headers", [])
                    if key.lower() != b"x-request-id"
                ]
                headers.append(
                    (b"x-request-id", request_id.encode())
                )
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            _REQUEST_ID_VAR.reset(token)
