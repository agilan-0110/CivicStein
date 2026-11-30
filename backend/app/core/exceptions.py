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

Register the handlers in the FastAPI application factory.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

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


def _error_response(
    status_code: int,
    code: str,
    message: str,
    detail: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        headers=headers,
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
        message=exc.message if exc.status_code != 500 else "An unexpected error occurred.",
        detail=exc.detail if exc.status_code != 500 else None,
    )


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Override FastAPI's default 422 response to use the standard error envelope.
    Pydantic validation errors are reformatted as a list in 'detail'.

    Each item contains a fixed message and, when known, the request source.
    """
    cleaned = []
    for error in exc.errors():
        location = error.get("loc", ())
        source = location[0] if location else None
        # Mapping keys and custom messages can contain submitted values.
        safe_location = [source] if source in ("body", "path", "query", "header", "cookie") else []
        cleaned.append({"loc": safe_location, "msg": "Invalid value."})
    return _error_response(
        status_code=422,
        code="VALIDATION_ERROR",
        message="Request validation failed.",
        detail=cleaned,
    )


async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Use the standard envelope for framework HTTP errors."""
    try:
        status = HTTPStatus(exc.status_code)
        code, message = status.name, status.phrase
    except ValueError:
        code, message = "HTTP_ERROR", "The request failed."
    if exc.status_code == 500:
        code, message = "INTERNAL_ERROR", "An unexpected error occurred."
    return _error_response(exc.status_code, code, message, headers=exc.headers)


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the exception type with the active request ID."""
    logger.error("Unhandled HTTP exception", extra={"exception_type": type(exc).__name__})
    return _error_response(
        status_code=500,
        code="INTERNAL_ERROR",
        message="An unexpected error occurred.",
    )
