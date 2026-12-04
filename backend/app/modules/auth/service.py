"""Authentication business rules: registration, login, refresh rotation,
logout, activation and password changes. Each mutating operation commits
exactly once; any error before the commit rolls the whole operation back."""

from __future__ import annotations

import hmac
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import (
    ActivationInvalidError,
    ConflictError,
    InvalidCredentialsError,
    NotFoundError,
    PasswordPolicyError,
    RegistrationFailedError,
    SessionInvalidError,
    TooManyRequestsError,
)
from app.core.security import (
    generate_secure_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_password,
)
from app.core.timeutil import as_utc, utcnow
from app.modules.audit import service as audit
from app.modules.auth import throttle
from app.modules.auth.jwt import encode_access_token
from app.modules.auth.models import ActivationToken, AuthSession
from app.modules.auth.password_policy import validate_password
from app.modules.auth.repository import ActivationRepository, SessionRepository
from app.modules.departments.models import DEPARTMENT_SEED
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

logger = logging.getLogger(__name__)

# Each login portal issues sessions only to these roles. The role is read
# from the database row; the portal value only narrows what is accepted.
PORTAL_ROLES: dict[str, frozenset[str]] = {
    "citizen": frozenset({"citizen"}),
    "department": frozenset({"official", "supervisor"}),
    "admin": frozenset({"admin"}),
}

_DEPARTMENTS = {code: department_id for department_id, code, _ in DEPARTMENT_SEED}
_JUDGE_ACCOUNTS = {
    "citizen": ("judge.citizen@example.com", "citizen", None),
    "roads": ("judge.roads@example.com", "official", _DEPARTMENTS["roads"]),
    "water": ("judge.water@example.com", "official", _DEPARTMENTS["water_supply"]),
    "supervisor": ("judge.supervisor@example.com", "supervisor", _DEPARTMENTS["roads"]),
    "admin": ("judge.admin@example.com", "admin", None),
}
SANDBOX_TTL_SECONDS = 3600


def is_sandbox_account(user: User) -> bool:
    return (
        user.is_active
        and bool(user.password_hash)
        and (user.email, user.role, user.department_id) in _JUDGE_ACCOUNTS.values()
    )


def _refresh_hash(secret: str, is_sandbox: bool) -> str:
    # Older releases must not be able to refresh a sandbox session as a normal session.
    if is_sandbox:
        return hmac.digest(get_settings().secret_key.encode(), f"sandbox:v1:{secret}".encode(), "sha256").hex()
    return hash_token(secret)


def portal_for_role(role: str) -> str:
    """Login portal that serves a role (from the database row, never the client)."""
    return next(portal for portal, roles in PORTAL_ROLES.items() if role in roles)

_dummy_hash: str | None = None


def _equalizing_hash() -> str:
    """Hash verified for unknown emails so response timing does not reveal them."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(generate_secure_token(32))
    return _dummy_hash


@dataclass(frozen=True)
class IssuedSession:
    user: User
    session_id: uuid.UUID
    access_token: str
    refresh_token: str
    is_sandbox: bool = False


def _split_refresh_token(raw: str | None) -> tuple[uuid.UUID, str] | None:
    if not raw or "." not in raw or len(raw) > 200:
        return None
    session_part, _, secret = raw.partition(".")
    try:
        return uuid.UUID(hex=session_part), secret
    except ValueError:
        return None


def issue_activation_token(user_id: uuid.UUID, created_by: uuid.UUID | None) -> tuple[ActivationToken, str]:
    raw = generate_secure_token(32)
    token = ActivationToken(
        user_id=user_id,
        token_hash=hash_token(raw),
        created_by_user_id=created_by,
        expires_at=utcnow() + timedelta(seconds=get_settings().ACTIVATION_TOKEN_TTL_SECONDS),
    )
    return token, raw


def activation_link(raw_token: str) -> str:
    # Fragment, not query string: fragments are never sent to servers or logged.
    return f"{get_settings().FRONTEND_ORIGIN.rstrip('/')}/activate#token={raw_token}"


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)
        self.activations = ActivationRepository(db)

    # ------------------------------------------------------------ #
    # Registration (citizens only)
    # ------------------------------------------------------------ #
    async def register(
        self, *, email: str, password: str, display_name: str, preferred_language: str, client_ip: str
    ) -> User:
        retry = await throttle.registration_retry_after(self.db, client_ip)
        await self.db.commit()  # count the attempt even if it fails below
        if retry:
            raise TooManyRequestsError(retry)
        rules = validate_password(password, email=email, display_name=display_name)
        if rules:
            raise PasswordPolicyError(rules)
        password_hash = hash_password(password)
        if await self.users.get_by_email(email) is not None:
            raise RegistrationFailedError()
        user = User(
            email=email,
            password_hash=password_hash,
            display_name=display_name,
            role="citizen",
            department_id=None,
            preferred_language=preferred_language,
            is_active=True,
            password_updated_at=utcnow(),
        )
        try:
            await self.users.add(user)
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise RegistrationFailedError() from None
        logger.info("Citizen registered", extra={"user_id": str(user.id)})
        return user

    # ------------------------------------------------------------ #
    # Login
    # ------------------------------------------------------------ #
    async def login(self, *, email: str, password: str, client_ip: str, portal: str = "citizen") -> IssuedSession:
        retry = await throttle.login_retry_after(self.db, email, client_ip)
        if retry:
            raise TooManyRequestsError(retry)
        user = await self.users.get_by_email(email)
        if user is not None and user.password_hash:
            valid = verify_password(password, user.password_hash)
        else:
            verify_password(password, _equalizing_hash())
            valid = False
        allowed_roles = PORTAL_ROLES.get(portal, frozenset())
        # A wrong portal is indistinguishable from a wrong password, so the
        # response never reveals which role an account holds.
        if not valid or user is None or not user.is_active or user.role not in allowed_roles:
            await throttle.record_login_failure(self.db, email, client_ip)
            await self.db.commit()
            logger.info("Login failed")
            raise InvalidCredentialsError()

        await throttle.reset_login(self.db, email, client_ip)
        if password_needs_rehash(user.password_hash or ""):
            user.password_hash = hash_password(password)
        user.last_login_at = utcnow()
        issued = await self._create_session(user)
        await self.db.commit()
        logger.info("Login succeeded", extra={"user_id": str(user.id)})
        return issued

    async def sandbox_login(
        self, *, role: str, client_ip: str, previous_token: str | None,
    ) -> IssuedSession:
        if not get_settings().PUBLIC_SANDBOX_ENABLED:
            raise NotFoundError()
        retry = await throttle.judge_login_retry_after(self.db, client_ip)
        await self.db.commit()
        if retry:
            raise TooManyRequestsError(retry)
        account = _JUDGE_ACCOUNTS.get(role)
        if account is None:
            raise InvalidCredentialsError()
        email, expected_role, department_id = account
        user = await self.users.get_by_email(email)
        if (
            user is None or not is_sandbox_account(user)
            or (user.role, user.department_id) != (expected_role, department_id)
        ):
            raise InvalidCredentialsError()

        previous = _split_refresh_token(previous_token)
        if previous:
            session_id, secret = previous
            session = await self.sessions.get(session_id)
            if session and session.revoked_reason == "sandbox_switch":
                raise ConflictError("The browser session changed. Reload before switching roles.")
            if session and session.revoked_at is None and as_utc(session.expires_at) > utcnow():
                if not await self.sessions.revoke_current(
                    session_id, _refresh_hash(secret, session.is_sandbox), "sandbox_switch",
                ):
                    raise ConflictError("The browser session changed. Reload before switching roles.")

        issued = await self._create_session(user, is_sandbox=True)
        await self.db.commit()
        return issued

    async def _create_session(self, user: User, *, is_sandbox: bool = False) -> IssuedSession:
        settings = get_settings()
        now = utcnow()
        secret = generate_secure_token(32)
        session = AuthSession(
            user_id=user.id,
            token_family_id=uuid.uuid4(),
            is_sandbox=is_sandbox,
            current_token_hash=_refresh_hash(secret, is_sandbox),
            refresh_expires_at=now + timedelta(
                seconds=min(SANDBOX_TTL_SECONDS, settings.REFRESH_TOKEN_TTL_SECONDS)
                if is_sandbox else settings.REFRESH_TOKEN_TTL_SECONDS
            ),
            expires_at=now + timedelta(
                seconds=min(SANDBOX_TTL_SECONDS, settings.SESSION_ABSOLUTE_TTL_SECONDS)
                if is_sandbox else settings.SESSION_ABSOLUTE_TTL_SECONDS
            ),
        )
        await self.sessions.add(session)
        return IssuedSession(
            user=user,
            session_id=session.id,
            access_token=self._access_token(user, session.id, is_sandbox=session.is_sandbox),
            refresh_token=f"{session.id.hex}.{secret}",
            is_sandbox=session.is_sandbox,
        )

    @staticmethod
    def _access_token(user: User, session_id: uuid.UUID, *, is_sandbox: bool) -> str:
        return encode_access_token(
            user_id=user.id, role=user.role, department_id=user.department_id, session_id=session_id,
            is_sandbox=is_sandbox,
        )

    # ------------------------------------------------------------ #
    # Refresh rotation with reuse detection
    # ------------------------------------------------------------ #
    async def refresh(self, raw_token: str | None, *, expected_session: str | None = None) -> IssuedSession:
        parsed = _split_refresh_token(raw_token)
        if parsed is None:
            raise SessionInvalidError()
        session_id, secret = parsed
        if expected_session and str(session_id) != expected_session:
            raise ConflictError("The browser session changed. Reload to continue.")
        session = await self.sessions.get(session_id)
        if session is None or session.revoked_at is not None:
            raise SessionInvalidError()
        presented = _refresh_hash(secret, session.is_sandbox)

        if not hmac.compare_digest(presented, session.current_token_hash):
            # The session id only reaches clients inside a refresh cookie, so a
            # mismatching secret means an already-rotated token was replayed.
            # Treat the whole lineage as stolen.
            await self.sessions.revoke_family(session.token_family_id, "reuse_detected")
            await self.db.commit()
            logger.warning("Refresh token reuse detected", extra={"session_id": str(session.id)})
            raise SessionInvalidError()

        now = utcnow()
        if as_utc(session.refresh_expires_at) <= now or as_utc(session.expires_at) <= now:
            await self.sessions.revoke(session.id, "expired")
            await self.db.commit()
            raise SessionInvalidError()

        user = await self.users.get(session.user_id)
        if user is None or not user.is_active or (
            session.is_sandbox and (not get_settings().PUBLIC_SANDBOX_ENABLED or not is_sandbox_account(user))
        ):
            await self.sessions.revoke(session.id, "user_inactive")
            await self.db.commit()
            raise SessionInvalidError()

        new_secret = generate_secure_token(32)
        refresh_expiry = min(
            now + timedelta(seconds=get_settings().REFRESH_TOKEN_TTL_SECONDS), as_utc(session.expires_at)
        )
        rotated = await self.sessions.rotate(
            session.id, old_hash=presented, new_hash=_refresh_hash(new_secret, session.is_sandbox),
            refresh_expires_at=refresh_expiry,
        )
        if not rotated:
            # Lost a race with a concurrent refresh of the same token.
            await self.sessions.revoke_family(session.token_family_id, "reuse_detected")
            await self.db.commit()
            raise SessionInvalidError()
        await self.db.commit()
        return IssuedSession(
            user=user,
            session_id=session.id,
            access_token=self._access_token(user, session.id, is_sandbox=session.is_sandbox),
            refresh_token=f"{session.id.hex}.{new_secret}",
            is_sandbox=session.is_sandbox,
        )

    async def logout(self, raw_token: str | None) -> None:
        parsed = _split_refresh_token(raw_token)
        if parsed is None:
            return
        session_id, secret = parsed
        session = await self.sessions.get(session_id)
        if session and hmac.compare_digest(_refresh_hash(secret, session.is_sandbox), session.current_token_hash):
            await self.sessions.revoke(session.id, "logout")
            await self.db.commit()

    # ------------------------------------------------------------ #
    # Account activation and password changes
    # ------------------------------------------------------------ #
    async def activate(self, *, raw_token: str, password: str) -> User:
        if not raw_token or len(raw_token) > 200:
            raise ActivationInvalidError()
        token = await self.activations.get_by_hash(hash_token(raw_token))
        if token is None or token.used_at is not None or as_utc(token.expires_at) <= utcnow():
            raise ActivationInvalidError()
        user = await self.users.get(token.user_id)
        if user is None or user.password_hash is not None:
            raise ActivationInvalidError()
        rules = validate_password(password, email=user.email, display_name=user.display_name)
        if rules:
            raise PasswordPolicyError(rules)
        if not await self.activations.claim(token.id):
            raise ActivationInvalidError()
        user.password_hash = hash_password(password)
        user.password_updated_at = utcnow()
        user.is_active = True
        await audit.record(self.db, action_code="user.activated", actor_user_id=user.id, target_user_id=user.id)
        await self.db.commit()
        return user

    async def change_password(
        self, *, user: User, session_id: uuid.UUID, current_password: str, new_password: str, client_ip: str
    ) -> None:
        retry = await throttle.login_retry_after(self.db, user.email, client_ip)
        if retry:
            raise TooManyRequestsError(retry)
        if not user.password_hash or not verify_password(current_password, user.password_hash):
            await throttle.record_login_failure(self.db, user.email, client_ip)
            await self.db.commit()
            raise InvalidCredentialsError("The current password is incorrect.")
        if new_password == current_password:
            raise PasswordPolicyError(["same_as_current"])
        rules = validate_password(new_password, email=user.email, display_name=user.display_name)
        if rules:
            raise PasswordPolicyError(rules)
        user.password_hash = hash_password(new_password)
        user.password_updated_at = utcnow()
        await self.sessions.revoke_all_for_user(user.id, "password_changed", except_session_id=session_id)
        await self.db.commit()

    async def create_admin_directly(self, *, email: str, password: str, display_name: str) -> User | None:
        """Bootstrap only (scripts/bootstrap_admin.py). Not reachable from any route.
        Returns None when the account already exists."""
        if await self.users.get_by_email(email) is not None:
            return None
        rules = validate_password(password, email=email, display_name=display_name)
        if rules:
            raise PasswordPolicyError(rules)
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name=display_name,
            role="admin",
            department_id=None,
            is_active=True,
            password_updated_at=utcnow(),
        )
        await self.users.add(user)
        await audit.record(
            self.db, action_code="admin.bootstrapped", actor_user_id=None, target_user_id=user.id,
            detail={"role": "admin"},
        )
        await self.db.commit()
        return user
