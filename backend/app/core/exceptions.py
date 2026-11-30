"""
Standardized exception hierarchy and HTTP error handlers for CivicStein.

All errors returned to clients use this envelope:

    {
        "error": {
            "code": "NOT_FOUND",
            "message": "Human-readable description.",
            "detail": null | <any>
        }
    }

Register the three handler functions in main.py via app.add_exception_handler().
"""

from __future__ import annotations

import logging
import traceback
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Base exception
# ------------------------------------------------------------------ #


class AppError(Exception):
    """
    Base class for all application-defined errors.

    Subclass this to define new error types. The global exception handler
    in main.py catches AppError and serialises it to the standard envelope.
    """

    status_code: int = 500
    code: str = "APP_ERROR"

    def __init__(
        self,
        message: str = "An application error occurred.",
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


# ------------------------------------------------------------------ #
# Concrete error subclasses
# ------------------------------------------------------------------ #


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"

    def __init__(
        self, message: str = "The requested resource was not found.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"

    def __init__(
        self, message: str = "A conflict occurred with the current state.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"

    def __init__(
        self, message: str = "You do not have permission to perform this action.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class UnauthorizedError(AppError):
    status_code = 401
    code = "UNAUTHORIZED"

    def __init__(
        self, message: str = "Authentication is required.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"

    def __init__(
        self, message: str = "The service is temporarily unavailable.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class AppValidationError(AppError):
    """
    Application-level validation error (distinct from Pydantic's ValidationError).
    Use for domain rule violations, not for request schema errors.
    """

    status_code = 422
    code = "VALIDATION_ERROR"

    def __init__(
        self, message: str = "The request contains invalid data.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


class ConfigurationError(AppError):
    """
    Raised when required configuration is absent or invalid.
    Fail-fast at startup or at first use of the misconfigured component.
    """

    status_code = 500
    code = "CONFIGURATION_ERROR"

    def __init__(
        self, message: str = "A required configuration value is missing or invalid.", detail: Any = None
    ) -> None:
        super().__init__(message=message, detail=detail)


# ------------------------------------------------------------------ #
# Error response helper
# ------------------------------------------------------------------ #


def _error_response(status_code: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "detail": detail}},
    )


# ------------------------------------------------------------------ #
# Exception handlers (register in main.py)
# ------------------------------------------------------------------ #


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Handle all AppError subclasses with their defined status code and code."""
    return _error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        detail=exc.detail,
    )


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Override FastAPI's default 422 response to use the standard error envelope.
    Pydantic validation errors are reformatted as a list in 'detail'.

    Raw user input is stripped from 'input' fields to avoid echoing
    potentially sensitive values back to the caller.
    """
    errors = exc.errors()
    cleaned = []
    for err in errors:
        safe_err: dict[str, Any] = {}
        for k, v in err.items():
            if k in ("url", "input"):
                # 'url' is verbose Pydantic internal; 'input' may contain
                # raw user-submitted values including credentials.
                continue
            safe_err[k] = v
        cleaned.append(safe_err)
    return _error_response(
        status_code=422,
        code="VALIDATION_ERROR",
        message="Request validation failed.",
        detail=cleaned,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch-all for unhandled exceptions. Logs the full traceback at ERROR level
    but returns only a generic message to the client (never leaks stack traces).
    """
    from app.core.config import get_settings  # avoid circular import at module level
    settings = get_settings()

    logger.error(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=exc,
    )

    detail: Any = None
    if settings.DEBUG:
        detail = {"exception_type": type(exc).__name__}

    return _error_response(
        status_code=500,
        code="INTERNAL_ERROR",
        message="An unexpected error occurred.",
        detail=detail,
    )
