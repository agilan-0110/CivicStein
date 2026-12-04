"""/api/v1/auth: routers validate and authorize; AuthService holds the rules."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import AppError, ConflictError, app_error_handler
from app.modules.auth.dependencies import CurrentUser, get_current_user, require_route_group
from app.modules.auth.http_security import (
    REFRESH_COOKIE_NAME,
    clear_refresh_cookie,
    client_ip,
    set_refresh_cookie,
    verify_cookie_request,
)
from app.modules.auth.schemas import (
    ActivateRequest,
    ActivateResponse,
    AuthResponse,
    ChangePasswordRequest,
    SandboxLoginRequest,
    LoginRequest,
    RegisterRequest,
)
from app.modules.auth.service import AuthService, IssuedSession, SANDBOX_TTL_SECONDS, portal_for_role
from app.modules.users.schemas import UserRead

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _session_response(issued: IssuedSession) -> JSONResponse:
    body = AuthResponse(
        access_token=issued.access_token,
        expires_in=get_settings().ACCESS_TOKEN_TTL_SECONDS,
        sandbox=issued.is_sandbox,
        user=UserRead.from_user(issued.user),
    )
    response = JSONResponse(body.model_dump(mode="json"))
    set_refresh_cookie(response, issued.refresh_token, ttl_limit=SANDBOX_TTL_SECONDS if issued.is_sandbox else None)
    return response


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserRead)
async def register(payload: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)) -> UserRead:
    user = await AuthService(db).register(
        email=payload.email,
        password=payload.password.get_secret_value(),
        display_name=payload.display_name,
        preferred_language=payload.preferred_language,
        client_ip=client_ip(request),
    )
    return UserRead.from_user(user)


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    issued = await AuthService(db).login(
        email=payload.email,
        password=payload.password.get_secret_value(),
        client_ip=client_ip(request),
        portal=payload.portal,
    )
    return _session_response(issued)


@router.post("/sandbox-login", response_model=AuthResponse)
async def sandbox_login(payload: SandboxLoginRequest, request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    verify_cookie_request(request)
    issued = await AuthService(db).sandbox_login(
        role=payload.role,
        client_ip=client_ip(request),
        previous_token=request.cookies.get(REFRESH_COOKIE_NAME),
    )
    return _session_response(issued)


@router.post("/refresh", response_model=AuthResponse)
async def refresh(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    verify_cookie_request(request)
    try:
        issued = await AuthService(db).refresh(
            request.cookies.get(REFRESH_COOKIE_NAME),
            expected_session=request.headers.get("X-CivicStein-Session"),
        )
    except ConflictError:
        # Another tab changed accounts. Leave its cookie intact.
        raise
    except AppError as exc:
        response = await app_error_handler(request, exc)
        clear_refresh_cookie(response)
        return response
    return _session_response(issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    verify_cookie_request(request)
    await AuthService(db).logout(request.cookies.get(REFRESH_COOKIE_NAME))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(response)
    return response


@router.post("/activate", response_model=ActivateResponse)
async def activate(payload: ActivateRequest, db: AsyncSession = Depends(get_db)) -> ActivateResponse:
    user = await AuthService(db).activate(
        raw_token=payload.token.get_secret_value(), password=payload.password.get_secret_value()
    )
    # Only the holder of a valid single-use token learns which portal to use.
    return ActivateResponse(portal=portal_for_role(user.role))


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await AuthService(db).change_password(
        user=current.user,
        session_id=current.session_id,
        current_password=payload.current_password.get_secret_value(),
        new_password=payload.new_password.get_secret_value(),
        client_ip=client_ip(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserRead)
async def me(current: CurrentUser = Depends(require_route_group("auth_me"))) -> UserRead:
    return UserRead.from_user(current.user)
