"""Create the first CivicStein administrator (local, one-time).

Usage (from backend/, with DATABASE_URL configured and migrations applied):

    python -m scripts.bootstrap_admin --email admin@example.org

The password is read from BOOTSTRAP_ADMIN_PASSWORD or prompted for with
hidden input. The email may also come from BOOTSTRAP_ADMIN_EMAIL. The same
password policy as registration applies. Running it again for an existing
email changes nothing. The password and its hash are never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import ValidationError  # noqa: E402

from app.core.exceptions import ConfigurationError, PasswordPolicyError  # noqa: E402
from app.modules.users.schemas import EmailField  # noqa: E402


async def run(email: str, password: str, display_name: str, session_factory=None) -> int:
    from app.core.database import dispose_engine, get_session_factory
    from app.modules.auth.service import AuthService

    factory = session_factory or get_session_factory()
    try:
        async with factory() as db:
            try:
                user = await AuthService(db).create_admin_directly(
                    email=email, password=password, display_name=display_name
                )
            except PasswordPolicyError as exc:
                print(f"Password rejected by policy: {', '.join(exc.detail)}")
                return 2
    finally:
        if session_factory is None:
            await dispose_engine()
    if user is None:
        print("No changes: an account with this email already exists.")
        return 0
    print("Administrator account created. Sign in through the web application.")
    return 0


def _read_password() -> str:
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if password:
        return password
    if not sys.stdin.isatty():
        raise SystemExit("Set BOOTSTRAP_ADMIN_PASSWORD or run interactively.")
    first = getpass.getpass("Administrator password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords did not match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create the first CivicStein administrator.")
    parser.add_argument("--email", default=os.environ.get("BOOTSTRAP_ADMIN_EMAIL", ""))
    parser.add_argument("--display-name", default="Administrator")
    args = parser.parse_args(argv)
    try:
        email = EmailField(email=args.email).email
    except ValidationError:
        print("Provide a valid --email or BOOTSTRAP_ADMIN_EMAIL.")
        return 2
    try:
        return asyncio.run(run(email, _read_password(), args.display_name.strip() or "Administrator"))
    except ConfigurationError:
        print("Application configuration is invalid. Check backend/.env.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
