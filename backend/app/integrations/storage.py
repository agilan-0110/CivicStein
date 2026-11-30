"""
Supabase Storage integration for CivicStein.

ARCHITECTURAL BOUNDARY
======================
All relational application data (complaints, users, incidents, tasks, etc.)
is accessed exclusively through SQLAlchemy sessions obtained via
core/database.get_db(). The Supabase Python client in this module is used
exclusively for Supabase Storage operations (upload, download, signed URL
generation, deletion). Do not use supabase.table() or supabase.rpc() from
application code — use SQLAlchemy instead.

CREDENTIALS
===========
SUPABASE_SERVICE_KEY is NEVER logged or included in any response body.
This module only initializes the client when explicitly called; importing
this module or starting the application does not require Supabase credentials.
The /health (liveness) and /ready (readiness) endpoints start without them.

USAGE
=====
Credentials are required only when Storage operations are actually performed
(evidence upload, signed URL generation, etc.). Those features are introduced
in the evidence specification, not here.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.core.exceptions import ConfigurationError

if TYPE_CHECKING:
    from supabase import Client

logger = logging.getLogger(__name__)

# Module-level singleton; None until first call to get_supabase_client()
_client: "Client | None" = None


def get_supabase_client() -> "Client":
    """
    Return the Supabase client singleton, initialising it on first call.

    Raises ConfigurationError if SUPABASE_URL or SUPABASE_SERVICE_KEY are
    absent or empty. This error is raised only when the client is actually
    requested, not at import time or application startup.

    SECURITY: SUPABASE_SERVICE_KEY is passed directly to the Supabase client
    and is never logged, stored in module state beyond the client object,
    or included in any response.
    """
    global _client

    if _client is not None:
        return _client

    from app.core.config import get_settings

    settings = get_settings()

    if not settings.SUPABASE_URL:
        raise ConfigurationError(
            "SUPABASE_URL is required to use Storage features. "
            "Set it in your .env file (see docs/ENVIRONMENT.md)."
        )
    if not settings.supabase_service_key:
        raise ConfigurationError(
            "SUPABASE_SERVICE_KEY is required to use Storage features. "
            "Set it in your .env file (see docs/ENVIRONMENT.md). "
            "Never commit this value to version control."
        )

    from supabase import create_client

    try:
        _client = create_client(settings.SUPABASE_URL, settings.supabase_service_key)
    except Exception:
        logger.warning("Supabase Storage client initialization failed")

    if _client is None:
        raise ConfigurationError("Supabase Storage client could not be initialized.")
    logger.info("Supabase Storage client initialized")
    return _client


def get_storage_client():
    """
    Return the Supabase StorageClient.

    This is a FastAPI Depends-compatible function. Only call it from
    endpoints that require Storage operations (evidence upload, etc.).
    """
    client = get_supabase_client()
    try:
        return client.storage
    except Exception:
        logger.warning("Supabase Storage interface initialization failed")

    raise ConfigurationError("Supabase Storage interface could not be initialized.")


def reset_client() -> None:
    """
    Reset the Supabase client singleton.

    Intended for use in tests that need to inject different credentials.
    """
    global _client
    _client = None
