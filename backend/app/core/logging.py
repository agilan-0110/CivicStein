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
_SENSITIVE_FIELDS = frozenset(
    {"password", "token", "secret", "key", "audio_path", "location"}
)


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
            "message": record.getMessage(),
            "request_id": get_request_id() or None,
        }

        # Include exception info when present
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)

        # Merge any extra fields, redacting sensitive ones
        skip = {
            "msg", "args", "levelname", "levelno", "pathname", "filename",
            "module", "exc_info", "exc_text", "stack_info", "lineno",
            "funcName", "created", "msecs", "relativeCreated", "thread",
            "threadName", "processName", "process", "name", "message",
        }
        for k, v in record.__dict__.items():
            if k.startswith("_") or k in skip:
                continue
            # Redact any field whose name contains a sensitive keyword,
            # or whose value is a dict/object that might contain one.
            if any(sensitive in k.lower() for sensitive in _SENSITIVE_FIELDS):
                entry[k] = "[REDACTED]"
            elif isinstance(v, dict):
                # Shallow-redact dict values whose keys look sensitive
                entry[k] = {
                    dk: "[REDACTED]" if any(s in dk.lower() for s in _SENSITIVE_FIELDS) else dv
                    for dk, dv in v.items()
                }
            else:
                entry[k] = v

        try:
            return json.dumps(entry, default=str)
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
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = [handler]
        uv_logger.propagate = False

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
        set_request_id(request_id)

        async def send_with_header(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append(
                    (b"x-request-id", request_id.encode())
                )
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            set_request_id("")
