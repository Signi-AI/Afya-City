from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rate_limit import AuthRateLimiter, extract_client_ip, get_auth_rate_limiter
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
from app.services.auth import (
    BEARER_AUTH_HEADERS,
    AuthenticatedPrincipal,
    authenticate_token,
    authenticate_user_login,
    build_current_user_response,
    setup_user_totp,
    verify_user_totp,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)


def _require_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
            headers=BEARER_AUTH_HEADERS,
        )
    return credentials.credentials


def get_current_user(
    token: Annotated[str, Depends(_require_bearer_token)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    principal = authenticate_token(db, token, allowed_token_types={TOKEN_TYPE_ACCESS})
    return principal.user


def get_totp_principal(
    token: Annotated[str, Depends(_require_bearer_token)],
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
    principal: Annotated[AuthenticatedPrincipal, Depends(get_totp_principal)],
    db: Annotated[Session, Depends(get_db)],
) -> TotpSetupResponse:
    return setup_user_totp(db, principal)


@router.post("/totp/verify", response_model=TotpVerifyResponse)
def totp_verify(
    payload: TotpVerifyRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_totp_principal)],
    db: Annotated[Session, Depends(get_db)],
    rate_limiter: Annotated[AuthRateLimiter, Depends(get_auth_rate_limiter)],
) -> TotpVerifyResponse:
    return verify_user_totp(db, principal, payload, rate_limiter=rate_limiter)


@router.get("/me", response_model=CurrentUserResponse)
def read_current_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> CurrentUserResponse:
    return build_current_user_response(current_user)


@router.post("/logout", response_model=LogoutResponse)
def logout(
    current_user: Annotated[User, Depends(get_current_user)],
) -> LogoutResponse:
    _ = current_user
    return LogoutResponse(status="logged_out")
