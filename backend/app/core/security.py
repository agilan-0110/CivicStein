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
from argon2.exceptions import VerificationError, VerifyMismatchError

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
    Re-raises VerificationError (and its subclasses other than
    VerifyMismatchError) so that callers can distinguish a wrong password
    from a corrupt hash record.
    """
    try:
        return _ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False
    except VerificationError:
        raise


def generate_secure_token(nbytes: int = 32) -> str:
    """
    Generate a cryptographically random URL-safe base64 token.

    The default nbytes=32 produces 256 bits of entropy, meeting the ≥256-bit
    requirement for guest tracking tokens (security steering file).

    32 bytes of raw entropy → ~43 URL-safe base64 characters (no padding).
    """
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """
    Compute the SHA-256 hex digest of a token string.

    Use this to store tokens at rest without keeping the plaintext.
    The returned string is 64 hexadecimal characters.
    """
    return hashlib.sha256(token.encode()).hexdigest()
