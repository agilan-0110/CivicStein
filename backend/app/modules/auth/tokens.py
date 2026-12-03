"""Reusable guest credential utilities (REQ-A02).

Spec 03 issues one credential per guest complaint. Credentials:
- carry 256 bits of CSPRNG randomness,
- are stored only as a digest bound to one resource id,
- travel only in the Authorization header (never URLs or logs),
- can never verify against any other resource.
"""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from app.core.security import generate_secure_token, hash_token

GUEST_CREDENTIAL_BYTES = 32  # 256 bits


def generate_guest_credential() -> str:
    return generate_secure_token(GUEST_CREDENTIAL_BYTES)


def hash_guest_credential(token: str) -> str:
    return hash_token(token)


def bind_credential_to_resource(token_hash: str, resource_id: UUID) -> str:
    """Digest that is only reproducible for this exact resource id."""
    return hashlib.sha256(f"{token_hash}:{resource_id}".encode()).hexdigest()


def verify_guest_credential(token: str | None, stored_binding_digest: str | None, resource_id: UUID) -> bool:
    if not token or not stored_binding_digest:
        return False
    expected = bind_credential_to_resource(hash_guest_credential(token), resource_id)
    return hmac.compare_digest(expected, stored_binding_digest)


def extract_guest_credential_from_header(authorization_header: str | None) -> str | None:
    """Parse 'Bearer <token>'. Query strings and paths are never consulted."""
    if not authorization_header:
        return None
    scheme, _, credential = authorization_header.strip().partition(" ")
    credential = credential.strip()
    if scheme.lower() != "bearer" or not credential or " " in credential:
        return None
    return credential
