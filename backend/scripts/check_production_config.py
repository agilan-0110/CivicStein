"""Validate the production settings rules without real secrets (Phase 7).

Builds Settings and the FastAPI app with APP_ENV=production and placeholder values generated in memory, then
checks that unsafe variants are rejected. Never prints values. Run from backend/:
    python -m scripts.check_production_config
"""

from __future__ import annotations

import os
import secrets
import sys

BASE = {
    "APP_ENV": "production", "DEBUG": "false", "SECRET_KEY": secrets.token_urlsafe(48),
    "DATABASE_URL": "postgresql+asyncpg://user:placeholder@pooler.example.invalid:5432/postgres",
    "FRONTEND_ORIGIN": "https://civicstein-web.onrender.com", "COOKIE_SECURE": "true", "COOKIE_SAMESITE": "lax",
    "ALLOWED_ORIGINS": "", "LOG_LEVEL": "INFO", "EMBEDDING_BACKEND": "fastembed",
}
UNSAFE = {
    "debug_enabled": {"DEBUG": "true"},
    "http_origin": {"FRONTEND_ORIGIN": "http://civicstein-web.onrender.com"},
    "wildcard_origin": {"ALLOWED_ORIGINS": "*"},
    "weak_secret": {"SECRET_KEY": "change-me"},
    "insecure_cookie": {"COOKIE_SECURE": "false"},
}


def build(overrides: dict[str, str]):
    os.environ.update({**BASE, **overrides})
    from app.core.config import Settings, get_settings

    get_settings.cache_clear()
    return Settings()


def main() -> int:
    ok = True
    settings = build({})
    print("production settings valid: yes")
    print("allowed origins:", settings.allowed_origins_list)
    print("cookie secure:", settings.cookie_secure, "| samesite:", settings.cookie_samesite)
    from app.main import create_app

    app = create_app()
    print("docs disabled:", app.docs_url is None and app.openapi_url is None)
    ok &= app.docs_url is None and app.openapi_url is None
    for name, overrides in UNSAFE.items():
        try:
            build(overrides)
            print(f"UNSAFE ACCEPTED: {name}")
            ok = False
        except Exception as exc:  # noqa: BLE001 - expected rejection
            print(f"rejected as expected: {name} ({type(exc).__name__})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
