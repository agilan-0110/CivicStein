"""Provider HTTP error mapping."""

import httpx
import pytest

from app.intelligence.providers import ProviderError, _check


@pytest.mark.parametrize("status,code,retryable", [
    (429, "provider_rate_limited", True), (500, "provider_error", True), (503, "provider_error", True),
    (408, "provider_http_408", True), (401, "provider_auth", False), (403, "provider_auth", False),
    (404, "model_unavailable", False), (400, "provider_http_400", False),
])
def test_status_mapping(status, code, retryable):
    with pytest.raises(ProviderError) as err:
        _check(httpx.Response(status, text="secret-body-not-logged"))
    assert (err.value.code, err.value.retryable) == (code, retryable)
    assert "secret-body" not in err.value.code


def test_success_passes():
    _check(httpx.Response(200, json={}))


@pytest.mark.parametrize("error_code,code,retryable", [
    ("json_validate_failed", "provider_invalid_json", True),
    ("context_length_exceeded", "provider_context_too_long", False),
    ("model_decommissioned", "model_unavailable", False),
    ("something_else", "provider_http_400", False),
])
def test_400_uses_only_the_machine_error_code(error_code, code, retryable):
    body = {"error": {"code": error_code, "message": "secret prompt echo", "failed_generation": "secret text"}}
    with pytest.raises(ProviderError) as err:
        _check(httpx.Response(400, json=body))
    assert (err.value.code, err.value.retryable) == (code, retryable)
    assert "secret" not in err.value.code


def test_400_with_oversized_or_non_ascii_code_is_not_trusted():
    with pytest.raises(ProviderError) as err:
        _check(httpx.Response(400, json={"error": {"code": "x" * 100}}))
    assert err.value.code == "provider_http_400"
