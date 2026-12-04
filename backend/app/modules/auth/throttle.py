"""PostgreSQL-backed fixed-window rate limiting (no Redis).

Keys are HMAC-SHA256 digests of the normalized email and client IP, so
counters never store raw emails or addresses. Known and unknown emails use
identical counters, so throttling reveals nothing about account existence.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.modules.auth.models import RateLimitCounter

SCOPE_EMAIL_IP = "login_email_ip"
SCOPE_IP = "login_ip"
SCOPE_REGISTER = "register_ip"


@dataclass(frozen=True)
class Window:
    start: datetime
    retry_after: int


def _key(scope: str, value: str) -> str:
    secret = get_settings().secret_key.encode()
    return hmac.new(secret, f"{scope}:{value}".encode(), hashlib.sha256).hexdigest()


def _window(seconds: int, now: datetime | None = None) -> Window:
    now = now or utcnow()
    start_ts = int(now.timestamp()) // seconds * seconds
    start = datetime.fromtimestamp(start_ts, tz=now.tzinfo)
    retry = int((start + timedelta(seconds=seconds) - now).total_seconds()) + 1
    return Window(start=start, retry_after=max(1, retry))


async def _count(db: AsyncSession, scope: str, key: str, window: Window) -> int:
    value = await db.scalar(
        select(RateLimitCounter.attempt_count).where(
            RateLimitCounter.scope == scope,
            RateLimitCounter.key_hash == key,
            RateLimitCounter.window_start == window.start,
        )
    )
    return int(value or 0)


async def _increment(db: AsyncSession, scope: str, key: str, window: Window) -> int:
    dialect = db.get_bind().dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    stmt = (
        insert(RateLimitCounter)
        .values(scope=scope, key_hash=key, window_start=window.start, attempt_count=1)
        .on_conflict_do_update(
            index_elements=["scope", "key_hash", "window_start"],
            set_={"attempt_count": RateLimitCounter.attempt_count + 1},
        )
        .returning(RateLimitCounter.attempt_count)
    )
    count = int((await db.execute(stmt)).scalar_one())
    # Opportunistic pruning keeps the table small without a background job.
    await db.execute(
        delete(RateLimitCounter).where(
            RateLimitCounter.scope == scope,
            RateLimitCounter.window_start < window.start - timedelta(days=1),
        )
    )
    return count


def _login_keys(email: str, ip: str) -> tuple[str, str]:
    return _key(SCOPE_EMAIL_IP, f"{email}|{ip}"), _key(SCOPE_IP, ip)


async def login_retry_after(db: AsyncSession, email: str, ip: str) -> int | None:
    """Return seconds to wait if either login limit is already reached."""
    settings = get_settings()
    window = _window(settings.LOGIN_WINDOW_SECONDS)
    email_key, ip_key = _login_keys(email, ip)
    if await _count(db, SCOPE_EMAIL_IP, email_key, window) >= settings.LOGIN_MAX_ATTEMPTS_PER_EMAIL_IP:
        return window.retry_after
    if await _count(db, SCOPE_IP, ip_key, window) >= settings.LOGIN_MAX_ATTEMPTS_PER_IP:
        return window.retry_after
    return None


async def record_login_failure(db: AsyncSession, email: str, ip: str) -> None:
    window = _window(get_settings().LOGIN_WINDOW_SECONDS)
    email_key, ip_key = _login_keys(email, ip)
    await _increment(db, SCOPE_EMAIL_IP, email_key, window)
    await _increment(db, SCOPE_IP, ip_key, window)


async def reset_login(db: AsyncSession, email: str, ip: str) -> None:
    email_key, _ = _login_keys(email, ip)
    await db.execute(
        delete(RateLimitCounter).where(
            RateLimitCounter.scope == SCOPE_EMAIL_IP, RateLimitCounter.key_hash == email_key
        )
    )


async def guest_report_retry_after(db: AsyncSession, ip: str) -> int | None:
    """Count this guest submission; return seconds to wait once over the limit."""
    settings = get_settings()
    window = _window(settings.GUEST_REPORTS_WINDOW_SECONDS)
    count = await _increment(db, "report_ip", _key("report_ip", ip), window)
    return window.retry_after if count > settings.GUEST_REPORTS_MAX_PER_IP else None


PUBLIC_READ_WINDOW_SECONDS = 60
PUBLIC_READ_MAX_PER_IP = 120


async def public_read_retry_after(db: AsyncSession, ip: str) -> int | None:
    """Count this public map read (Spec 10); return seconds to wait once over the limit."""
    window = _window(PUBLIC_READ_WINDOW_SECONDS)
    count = await _increment(db, "public_ip", _key("public_ip", ip), window)
    return window.retry_after if count > PUBLIC_READ_MAX_PER_IP else None


async def registration_retry_after(db: AsyncSession, ip: str) -> int | None:
    """Count this registration attempt; return seconds to wait once over the limit."""
    settings = get_settings()
    window = _window(settings.REGISTRATION_WINDOW_SECONDS)
    count = await _increment(db, SCOPE_REGISTER, _key(SCOPE_REGISTER, ip), window)
    return window.retry_after if count > settings.REGISTRATION_MAX_PER_IP else None


async def judge_login_retry_after(db: AsyncSession, ip: str) -> int | None:
    """Count all judge attempts across roles, independently of manual login."""
    window = _window(300)
    count = await _increment(db, "judge_login_ip", _key("judge_login_ip", ip), window)
    return window.retry_after if count > 15 else None
