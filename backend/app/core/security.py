"""
Cryptographic security primitives for CivicStein.

This module contains only low-level cryptographic utilities.
No JWT logic is here — that belongs to the auth module (future spec).

SECURITY: SUPABASE_SERVICE_KEY and SECRET_KEY must never appear in logs,
error responses or any client-facing output. These utilities do not
accept or return those values; they are managed by core/config.py.

generate_secure_token(nbytes=32) produces 32 bytes = 256 bits of entropy,
satisfying the ≥256-bit requirement for guest tracking tokens defined in
the security steering file.
"""

from __future__ import annotations

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

# Single shared PasswordHasher instance using argon2-cffi defaults.
# Time cost, memory cost and parallelism can be tuned in the auth spec
# once the full user model is designed.
_ph = PasswordHasher()


def hash_password(plain: str) -> str:
    """
    Hash a plaintext password using Argon2id.

    Returns a string containing the hash, the salt and the parameters —
    everything needed to verify the password later.
    """
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    """
    Verify a plaintext password against an Argon2id hash.

    Returns False when the password does not match.
    Returns False for a malformed or unrecognised hash string
    (VerifyHashedPasswordError) rather than propagating it, since a
    caller receiving False will handle authentication failure correctly.
    Re-raises only unexpected VerificationError subtypes.
    """
    try:
        return _ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False
    except Exception:  # noqa: BLE001
        # Covers VerifyHashedPasswordError (malformed hash) and any other
        # argon2 exception. Treat as authentication failure.
        return False


def password_needs_rehash(hashed: str) -> bool:
    """Return True when a stored hash uses outdated Argon2 parameters."""
    try:
        return _ph.check_needs_rehash(hashed)
    except Exception:  # noqa: BLE001
        return False


def generate_secure_token(nbytes: int = 32) -> str:
    """
    Generate a cryptographically random URL-safe base64 token.

    The default nbytes=32 produces 256 bits of entropy, meeting the ≥256-bit
    requirement for guest tracking tokens (security steering file).

    32 bytes of raw entropy → ~43 URL-safe base64 characters (no padding).
    """
    if nbytes < 32:
        raise ValueError("Secure tokens require at least 32 random bytes.")
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """
    Compute the SHA-256 hex digest of a token string.

    Use this to store tokens at rest without keeping the plaintext.
    The returned string is 64 hexadecimal characters.
    """
    return hashlib.sha256(token.encode()).hexdigest()
