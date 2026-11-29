"""
Tests for the Supabase storage integration module.

Verifies that:
  - The module imports cleanly without Supabase credentials
  - The application starts and the health endpoint responds without credentials
  - Calling get_supabase_client() raises ConfigurationError when credentials
    are absent, not at import time
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


def test_storage_module_imports_without_credentials(patched_env) -> None:
    """
    Importing storage.py must not raise even when SUPABASE_URL and
    SUPABASE_SERVICE_KEY are absent. The error is deferred to first use.
    """
    from app.integrations import storage  # noqa: F401


def test_get_supabase_client_raises_without_url(patched_env) -> None:
    """
    get_supabase_client() raises ConfigurationError when SUPABASE_URL is empty.
    The app started successfully (health endpoint passes); this tests
    the lazy-init error path.
    """
    import os
    from unittest.mock import patch

    from app.core.config import get_settings
    from app.core.exceptions import ConfigurationError
    from app.integrations.storage import reset_client

    reset_client()
    get_settings.cache_clear()

    with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_SERVICE_KEY": ""}):
        get_settings.cache_clear()
        from app.integrations.storage import get_supabase_client

        with pytest.raises(ConfigurationError) as exc_info:
            get_supabase_client()

    assert "SUPABASE_URL" in str(exc_info.value)

    # Restore cache for subsequent tests
    get_settings.cache_clear()
    reset_client()


@pytest.mark.asyncio
async def test_health_endpoint_works_without_supabase_credentials(
    client: AsyncClient,
) -> None:
    """
    The liveness endpoint returns 200 even when no Supabase credentials
    are configured, confirming credentials are truly optional at startup.
    """
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
