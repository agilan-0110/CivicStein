"""Session and activation-token persistence with atomic state transitions."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.modules.auth.models import ActivationToken, AuthSession


class SessionRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, session: AuthSession) -> AuthSession:
        self.db.add(session)
        await self.db.flush()
        return session

    async def get(self, session_id: uuid.UUID) -> AuthSession | None:
        return await self.db.scalar(
            select(AuthSession).where(AuthSession.id == session_id).execution_options(populate_existing=True)
        )

    async def rotate(
        self, session_id: uuid.UUID, *, old_hash: str, new_hash: str, refresh_expires_at: datetime
    ) -> bool:
        """Single conditional UPDATE: only one concurrent caller can win."""
        result = await self.db.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.current_token_hash == old_hash,
                AuthSession.revoked_at.is_(None),
            )
            .values(
                current_token_hash=new_hash,
                previous_token_hash=old_hash,
                rotation_counter=AuthSession.rotation_counter + 1,
                refresh_expires_at=refresh_expires_at,
                last_used_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def revoke(self, session_id: uuid.UUID, reason: str) -> None:
        await self.db.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=utcnow(), revoked_reason=reason)
            .execution_options(synchronize_session=False)
        )

    async def revoke_current(self, session_id: uuid.UUID, token_hash: str, reason: str) -> bool:
        result = await self.db.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.current_token_hash == token_hash,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=utcnow(), revoked_reason=reason)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def revoke_family(self, family_id: uuid.UUID, reason: str) -> None:
        await self.db.execute(
            update(AuthSession)
            .where(AuthSession.token_family_id == family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=utcnow(), revoked_reason=reason)
            .execution_options(synchronize_session=False)
        )

    async def revoke_all_for_user(
        self, user_id: uuid.UUID, reason: str, *, except_session_id: uuid.UUID | None = None
    ) -> None:
        conditions = [AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)]
        if except_session_id is not None:
            conditions.append(AuthSession.id != except_session_id)
        await self.db.execute(
            update(AuthSession).where(*conditions)
            .values(revoked_at=utcnow(), revoked_reason=reason)
            .execution_options(synchronize_session=False)
        )


class ActivationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, token: ActivationToken) -> ActivationToken:
        self.db.add(token)
        await self.db.flush()
        return token

    async def get_by_hash(self, token_hash: str) -> ActivationToken | None:
        return await self.db.scalar(select(ActivationToken).where(ActivationToken.token_hash == token_hash))

    async def claim(self, token_id: uuid.UUID) -> bool:
        """Mark a token used. Fails if another request already used it."""
        result = await self.db.execute(
            update(ActivationToken)
            .where(ActivationToken.id == token_id, ActivationToken.used_at.is_(None))
            .values(used_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    async def invalidate_for_user(self, user_id: uuid.UUID) -> None:
        await self.db.execute(
            update(ActivationToken)
            .where(ActivationToken.user_id == user_id, ActivationToken.used_at.is_(None))
            .values(used_at=utcnow())
            .execution_options(synchronize_session=False)
        )
