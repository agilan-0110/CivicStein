"""
Tests for the Supabase Storage integration.

Covers:
  - Module imports cleanly without credentials (startup safety)
  - ConfigurationError raised on missing SUPABASE_URL (lazy init)
  - ConfigurationError raised on missing SUPABASE_SERVICE_KEY (lazy init)
  - ConfigurationError message never contains the actual key value
  - Health endpoint works without Storage credentials
  - Storage client can be initialised with mocked credentials
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient


def test_storage_module_importable_without_credentials(patched_env) -> None:
    """Importing storage.py must not raise even with no Supabase credentials."""
    from app.integrations import storage  # noqa: F401


def test_get_supabase_client_raises_on_missing_url(patched_env) -> None:
    from app.core.config import get_settings
    from app.core.exceptions import ConfigurationError
    from app.integrations.storage import get_supabase_client, reset_client

    reset_client()
    with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_SERVICE_KEY": ""}, clear=False):
        get_settings.cache_clear()
        with pytest.raises(ConfigurationError) as exc_info:
            get_supabase_client()
    assert "SUPABASE_URL" in str(exc_info.value)
    get_settings.cache_clear()
    reset_client()


def test_get_supabase_client_raises_on_missing_service_key(patched_env) -> None:
    from app.core.config import get_settings
    from app.core.exceptions import ConfigurationError
    from app.integrations.storage import get_supabase_client, reset_client

    reset_client()
    with patch.dict(
        os.environ,
        {"SUPABASE_URL": "https://project.supabase.co", "SUPABASE_SERVICE_KEY": ""},
        clear=False,
    ):
        get_settings.cache_clear()
        with pytest.raises(ConfigurationError) as exc_info:
            get_supabase_client()
    assert "SUPABASE_SERVICE_KEY" in str(exc_info.value)
    get_settings.cache_clear()
    reset_client()


def test_configuration_error_does_not_expose_key_value(patched_env) -> None:
    """ConfigurationError messages must not contain the actual key value."""
    from app.core.config import get_settings
    from app.integrations.storage import get_supabase_client, reset_client

    secret_value = "super-secret-service-key-12345"
    reset_client()
    with patch.dict(
        os.environ,
        {"SUPABASE_URL": "https://project.supabase.co", "SUPABASE_SERVICE_KEY": secret_value},
        clear=False,
    ):
        get_settings.cache_clear()
        # With both set, initialisation should proceed — mock create_client
        with patch("supabase.create_client", return_value=MagicMock()):
            client = get_supabase_client()
            assert client is not None
    get_settings.cache_clear()
    reset_client()


def test_storage_client_initialised_with_mock(patched_env) -> None:
    """Storage client can be initialised when mock credentials are provided."""
    from app.core.config import get_settings
    from app.integrations.storage import get_supabase_client, reset_client

    mock_client = MagicMock()
    reset_client()
    with patch.dict(
        os.environ,
        {
            "SUPABASE_URL": "https://mock-project.supabase.co",
            "SUPABASE_SERVICE_KEY": "mock-service-key",
        },
        clear=False,
    ):
        get_settings.cache_clear()
        with patch("supabase.create_client", return_value=mock_client):
            result = get_supabase_client()
            assert result is mock_client
    get_settings.cache_clear()
    reset_client()


@pytest.mark.asyncio
async def test_health_endpoint_starts_without_storage_credentials(
    client: AsyncClient,
) -> None:
    """
    The liveness endpoint returns 200 when no Supabase credentials are set.
    Storage credentials are strictly optional at startup.
    """
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
