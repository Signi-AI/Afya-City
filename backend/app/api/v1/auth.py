from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rate_limit import AuthRateLimiter, extract_client_ip, get_auth_rate_limiter
from app.core.rbac import get_current_user, require_bearer_token
from app.core.security import TOKEN_TYPE_ACCESS, TOKEN_TYPE_MFA_CHALLENGE
from app.models.auth import User
from app.schemas.auth import (
    CurrentUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    TotpSetupResponse,
    TotpVerifyRequest,
    TotpVerifyResponse,
)
from app.services.audit import AUDIT_ACTION_LOGOUT, record_audit_event
from app.services.auth import (
    AuthenticatedPrincipal,
    authenticate_token,
    authenticate_user_login,
    build_current_user_response,
    setup_user_totp,
    verify_user_totp,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def get_totp_principal(
    token: Annotated[str, Depends(require_bearer_token)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedPrincipal:
    return authenticate_token(
        db,
        token,
        allowed_token_types={TOKEN_TYPE_MFA_CHALLENGE, TOKEN_TYPE_ACCESS},
    )


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    rate_limiter: Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)],
) -> LoginResponse:
    return authenticate_user_login(
        db,
        payload,
        client_ip=extract_client_ip(request),
        rate_limiter=rate_limiter,
    )


@router.post("/totp/setup", response_model=TotpSetupResponse)
def totp_setup(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_totp_principal)],
    db: Annotated[Session, Depends(get_db)],
) -> TotpSetupResponse:
    return setup_user_totp(db, principal, client_ip=extract_client_ip(request))


@router.post("/totp/verify", response_model=TotpVerifyResponse)
def totp_verify(
    payload: TotpVerifyRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_totp_principal)],
    db: Annotated[Session, Depends(get_db)],
    rate_limiter: Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)],
) -> TotpVerifyResponse:
    return verify_user_totp(
        db,
        principal,
        payload,
        rate_limiter=rate_limiter,
        client_ip=extract_client_ip(request),
    )


@router.get("/me", response_model=CurrentUserResponse)
def read_current_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> CurrentUserResponse:
    return build_current_user_response(current_user)


@router.post("/logout", response_model=LogoutResponse)
def logout(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> LogoutResponse:
    record_audit_event(
        db,
        action=AUDIT_ACTION_LOGOUT,
        resource_type="user",
        actor_user_id=current_user.id,
        resource_id=current_user.id,
        facility_id=current_user.facility_id,
        ip_address=extract_client_ip(request),
        commit=True,
    )
    return LogoutResponse(status="logged_out")
