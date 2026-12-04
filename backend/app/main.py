"""
CivicStein FastAPI application entry point.

create_app() builds and returns a configured FastAPI instance.
app = create_app() at module level for use with uvicorn:

    uvicorn app.main:app --reload

Liveness vs. readiness:
  GET /api/v1/health  — LIVENESS: confirms the Python process is alive.
                        Never queries the database. Always returns 200.
  GET /api/v1/ready   — READINESS: confirms the app can serve traffic.
                        Queries the database; returns 503 if unreachable.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp

from app.core.config import get_settings
from app.core.database import check_database_connection, dispose_engine, get_db
from app.core.exceptions import (
    AppError,
    ServiceUnavailableError,
    app_error_handler,
    http_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from app.core.logging import RequestIDMiddleware, setup_logging
from app.modules.auth.dependencies import enforce_sandbox_read_only
from app.modules.auth.http_security import NoStoreMiddleware
from app.modules.auth.router import router as auth_router
from app.modules.complaints.router import router as complaints_router
from app.modules.incidents.intelligence_router import intelligence_router
from app.modules.incidents.router import correlations_router, incidents_router, staff_router
from app.modules.public.router import router as public_router
from app.modules.tasks.router import repair_router, tasks_router
from app.modules.users.router import admin_router, users_router

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Lifespan
# ------------------------------------------------------------------ #


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    logger.info(
        "CivicStein starting up",
        extra={
            "app_version": settings.APP_VERSION,
            "app_env": settings.APP_ENV,
        },
    )
    stop = asyncio.Event()
    worker = None
    if settings.WORKER_ENABLED:
        from app.workers.jobs import worker_loop

        # In-process worker (free tier, no Redis/Celery). Leases recover jobs after restarts.
        worker = asyncio.create_task(worker_loop(stop))
    yield
    stop.set()
    if worker is not None:
        try:
            await asyncio.wait_for(worker, timeout=10)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            worker.cancel()
    logger.info("CivicStein shutting down")
    await dispose_engine()


# ------------------------------------------------------------------ #
# Application factory
# ------------------------------------------------------------------ #


class CivicSteinApp(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # These must wrap Starlette's ServerErrorMiddleware so its 500
        # responses get CORS headers and an active request ID.
        app = CORSMiddleware(
            NoStoreMiddleware(super().build_middleware_stack()),
            allow_origins=self.state.allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID", "Retry-After"],
        )
        return RequestIDMiddleware(app)


def create_app() -> FastAPI:
    """
    Build and return the configured FastAPI application.

    This factory function enables testability: test suites can call
    create_app() with a patched get_settings() to obtain an isolated app.
    """
    settings = get_settings()

    # Logging must be configured before the app object is created so that
    # all subsequent imports that grab a logger see the correct handlers.
    setup_logging(settings.effective_log_level)

    app = CivicSteinApp(
        dependencies=[Depends(enforce_sandbox_read_only)],
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "CivicStein — Connecting failures. Reviving cities. "
            "AI-powered urban infrastructure intelligence platform."
        ),
        openapi_url="/openapi.json" if settings.APP_ENV != "production" else None,
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" else None,
        lifespan=lifespan,
        # Registering exception handlers here (rather than via
        # add_exception_handler) ensures Starlette's ServerErrorMiddleware
        # and ExceptionMiddleware both see them.
        exception_handlers={
            AppError: app_error_handler,  # type: ignore[dict-item]
            RequestValidationError: validation_error_handler,  # type: ignore[dict-item]
            HTTPException: http_error_handler,  # type: ignore[dict-item]
            Exception: unhandled_error_handler,  # type: ignore[dict-item]
        },
    )

    # ------------------------------------------------------------------ #
    app.state.allowed_origins = settings.allowed_origins_list

    # ------------------------------------------------------------------ #
    # Routes
    # ------------------------------------------------------------------ #

    @app.get("/", include_in_schema=False)
    async def root() -> dict:
        """Root endpoint. Returns a minimal response so Render health checks pass."""
        response: dict = {
            "message": "CivicStein API",
            "version": settings.APP_VERSION,
        }
        # Only advertise docs URL in non-production environments
        if settings.APP_ENV != "production":
            response["docs"] = "/docs"
        return response

    @app.get("/api/v1/health", tags=["health"])
    async def health() -> dict:
        """
        Liveness check — confirms the process is alive.

        Never queries the database. Always returns 200 as long as the
        Python process is running. Use this for Render/Kubernetes liveness probes.
        """
        return {
            "status": "ok",
            "version": settings.APP_VERSION,
            "env": settings.APP_ENV,
        }

    @app.get("/api/v1/ready", tags=["health"])
    async def ready(db: AsyncSession = Depends(get_db)) -> dict:
        """
        Readiness check — confirms the app can serve traffic.

        Runs SELECT 1 against the database. Returns 503 if the database
        is unreachable. Use this for Render/Kubernetes readiness probes.
        """
        ok = await check_database_connection(db)
        if ok:
            return {"status": "ready", "database": "connected"}
        raise ServiceUnavailableError(
            message="Database is unreachable.",
            detail={"database": "unreachable"},
        )

    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(admin_router)
    app.include_router(complaints_router)
    app.include_router(staff_router)
    app.include_router(incidents_router)
    app.include_router(intelligence_router)
    app.include_router(correlations_router)
    app.include_router(repair_router)
    app.include_router(tasks_router)
    app.include_router(public_router)

    return app


# ------------------------------------------------------------------ #
# Module-level app instance for uvicorn
# ------------------------------------------------------------------ #

app = create_app()
