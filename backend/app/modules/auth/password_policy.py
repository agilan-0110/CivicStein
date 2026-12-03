"""Password policy (REQ-A09): length 12-128, not the account identity,
not a common password. No character-class rules; any Unicode is allowed."""

from __future__ import annotations

from pathlib import Path

MIN_LENGTH = 12
MAX_LENGTH = 128

_COMMON_PASSWORDS: frozenset[str] = frozenset(
    line.strip().casefold()
    for line in Path(__file__).with_name("common_passwords.txt").read_text(encoding="utf-8").splitlines()
    if line.strip()
)


def common_password_count() -> int:
    return len(_COMMON_PASSWORDS)


def validate_password(password: str, *, email: str = "", display_name: str = "") -> list[str]:
    """Return violated rule codes; an empty list means the password is acceptable."""
    rules: list[str] = []
    if len(password) < MIN_LENGTH:
        rules.append("too_short")
    if len(password) > MAX_LENGTH:
        rules.append("too_long")
    folded = password.casefold()
    identities = {
        value
        for value in (email.strip().casefold(), email.split("@")[0].strip().casefold(), display_name.strip().casefold())
        if value
    }
    if folded in identities:
        rules.append("matches_identity")
    if folded in _COMMON_PASSWORDS:
        rules.append("common_password")
    return rules
