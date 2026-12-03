"""Audit writer. Runs inside the caller's transaction and never commits, so a
failed audit write rolls back the privileged action it describes."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_request_id
from app.modules.audit.models import AuditLog

_SECRET_MARKERS = ("password", "token", "hash", "secret", "activation_link", "cookie", "authorization")


def sanitize_detail(value: Any) -> Any:
    """Drop any key that looks secret, at any nesting depth."""
    if isinstance(value, dict):
        return {
            str(key): sanitize_detail(item)
            for key, item in value.items()
            if not any(marker in str(key).casefold() for marker in _SECRET_MARKERS)
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_detail(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


async def record(
    db: AsyncSession,
    *,
    action_code: str,
    actor_user_id: uuid.UUID | None,
    target_user_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_type="user" if actor_user_id else "system",
        action_code=action_code,
        target_user_id=target_user_id,
        request_id=get_request_id() or None,
        detail=sanitize_detail(detail or {}),
    )
    db.add(entry)
    await db.flush()
    return entry
