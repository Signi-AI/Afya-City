import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.rate_limit import (
    AuthRateLimiter,
    build_login_rate_limit_key,
    build_totp_rate_limit_key,
)
from app.core.security import (
    TOKEN_TYPE_ACCESS,
    TOKEN_TYPE_MFA_CHALLENGE,
    SecretDecryptionError,
    TokenError,
    build_totp_provisioning_uri,
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    decrypt_secret,
    encrypt_secret,
    generate_totp_secret,
    get_dummy_password_hash,
    verify_password,
    verify_totp_code,
)
from app.models.auth import User
from app.schemas.auth import (
    CurrentUserResponse,
    LoginRequest,
    LoginResponse,
    MfaChallengeResponse,
    TokenLoginResponse,
    TotpSetupResponse,
    TotpVerifyRequest,
    TotpVerifyResponse,
)
from app.services.audit import (
    AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE,
    AUDIT_ACTION_LOGIN_FAILED,
    AUDIT_ACTION_LOGIN_MFA_CHALLENGE,
    AUDIT_ACTION_LOGIN_SUCCESS,
    AUDIT_ACTION_TOTP_SETUP,
    AUDIT_ACTION_TOTP_VERIFY_FAILED,
    AUDIT_ACTION_TOTP_VERIFY_SUCCESS,
    record_audit_event,
)

BEARER_AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user: User
    token_type: str


def authenticate_token(
    db: Session,
    token: str,
    *,
    allowed_token_types: set[str],
) -> AuthenticatedPrincipal:
    try:
        payload = decode_token(token, expected_types=allowed_token_types)
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers=BEARER_AUTH_HEADERS,
        ) from exc

    user_id = uuid.UUID(str(payload["sub"]))
    user = db.scalar(select(User).options(joinedload(User.role)).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers=BEARER_AUTH_HEADERS,
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    token_type = str(payload["token_type"])
    if token_type == TOKEN_TYPE_ACCESS and user.role.requires_totp and not user.totp_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="TOTP MFA enrollment is required for this role.",
        )

    return AuthenticatedPrincipal(user=user, token_type=token_type)


def authenticate_user_login(
    db: Session,
    payload: LoginRequest,
    *,
    client_ip: str,
    rate_limiter: AuthRateLimiter,
) -> LoginResponse:
    normalized_identifier = payload.identifier.strip().lower()
    rate_limit_key = build_login_rate_limit_key(client_ip, normalized_identifier)
    rate_limiter.check_allowed(rate_limit_key)

    user = db.scalar(
        select(User)
        .options(joinedload(User.role))
        .where(
            or_(
                func.lower(User.email) == normalized_identifier,
                func.lower(User.username) == normalized_identifier,
            )
        )
    )
    if user is None:
        verify_password(payload.password, get_dummy_password_hash())
        rate_limiter.record_failure(rate_limit_key)
        record_audit_event(
            db,
            action=AUDIT_ACTION_LOGIN_FAILED,
            resource_type="auth",
            ip_address=client_ip,
            metadata={"reason": "invalid_credentials"},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
            headers=BEARER_AUTH_HEADERS,
        )

    if not verify_password(payload.password, user.password_hash):
        rate_limiter.record_failure(rate_limit_key)
        record_audit_event(
            db,
            action=AUDIT_ACTION_LOGIN_FAILED,
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=client_ip,
            metadata={"reason": "invalid_credentials"},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
            headers=BEARER_AUTH_HEADERS,
        )

    if not user.is_active:
        record_audit_event(
            db,
            action=AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE,
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=client_ip,
            metadata={"role_key": user.role.key},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    rate_limiter.clear(rate_limit_key)

    if user.role.requires_totp or user.totp_enabled:
        mfa_token, expires_in = create_mfa_challenge_token(
            user_id=user.id,
            role_key=user.role.key,
        )
        record_audit_event(
            db,
            action=AUDIT_ACTION_LOGIN_MFA_CHALLENGE,
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=client_ip,
            metadata={"role_key": user.role.key, "totp_enrolled": user.totp_enabled},
            commit=True,
        )
        return MfaChallengeResponse(
            mfa_required=True,
            totp_enrolled=user.totp_enabled,
            mfa_token=mfa_token,
            token_type="mfa_challenge",
            expires_in=expires_in,
        )

    access_token, expires_in = create_access_token(
        user_id=user.id,
        role_key=user.role.key,
        facility_id=user.facility_id,
    )
    user.last_login_at = datetime.now(UTC)
    record_audit_event(
        db,
        action=AUDIT_ACTION_LOGIN_SUCCESS,
        resource_type="user",
        actor_user_id=user.id,
        resource_id=user.id,
        facility_id=user.facility_id,
        ip_address=client_ip,
        metadata={"role_key": user.role.key},
        commit=False,
    )
    db.commit()
    return TokenLoginResponse(
        mfa_required=False,
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )


def setup_user_totp(
    db: Session,
    principal: AuthenticatedPrincipal,
    *,
    client_ip: str | None = None,
) -> TotpSetupResponse:
    user = principal.user
    if user.totp_enabled:
        error_status = (
            status.HTTP_403_FORBIDDEN
            if principal.token_type == TOKEN_TYPE_MFA_CHALLENGE
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(
            status_code=error_status,
            detail="TOTP is already enabled for this account.",
        )

    secret = generate_totp_secret()
    encrypted_secret = encrypt_secret(secret)
    provisioning_uri = build_totp_provisioning_uri(
        secret=secret,
        account_name=user.email,
    )
    user.totp_secret_encrypted = encrypted_secret
    user.totp_enabled = False
    record_audit_event(
        db,
        action=AUDIT_ACTION_TOTP_SETUP,
        resource_type="user",
        actor_user_id=user.id,
        resource_id=user.id,
        facility_id=user.facility_id,
        ip_address=client_ip,
        metadata={"token_type": principal.token_type},
        commit=False,
    )
    db.commit()

    return TotpSetupResponse(secret=secret, provisioning_uri=provisioning_uri)


def verify_user_totp(
    db: Session,
    principal: AuthenticatedPrincipal,
    payload: TotpVerifyRequest,
    *,
    rate_limiter: AuthRateLimiter,
    client_ip: str | None = None,
) -> TotpVerifyResponse:
    user = principal.user
    rate_limit_key = build_totp_rate_limit_key(user.id)
    rate_limiter.check_allowed(rate_limit_key)

    if not user.totp_secret_encrypted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="TOTP setup has not been initialized.",
        )

    try:
        secret = decrypt_secret(user.totp_secret_encrypted)
    except SecretDecryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored TOTP configuration could not be decrypted.",
        ) from exc

    if not verify_totp_code(secret, payload.code):
        rate_limiter.record_failure(rate_limit_key)
        record_audit_event(
            db,
            action=AUDIT_ACTION_TOTP_VERIFY_FAILED,
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=client_ip,
            metadata={"reason": "invalid_totp_code"},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid TOTP code.",
            headers=BEARER_AUTH_HEADERS,
        )

    access_token, expires_in = create_access_token(
        user_id=user.id,
        role_key=user.role.key,
        facility_id=user.facility_id,
    )
    user.totp_enabled = True
    user.last_login_at = datetime.now(UTC)
    record_audit_event(
        db,
        action=AUDIT_ACTION_TOTP_VERIFY_SUCCESS,
        resource_type="user",
        actor_user_id=user.id,
        resource_id=user.id,
        facility_id=user.facility_id,
        ip_address=client_ip,
        metadata={"role_key": user.role.key},
        commit=False,
    )
    db.commit()
    rate_limiter.clear(rate_limit_key)

    return TotpVerifyResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )


def build_current_user_response(user: User) -> CurrentUserResponse:
    return CurrentUserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        role_key=user.role.key,
        role_name=user.role.name,
        facility_id=user.facility_id,
        is_active=user.is_active,
        requires_totp=user.role.requires_totp,
        totp_enabled=user.totp_enabled,
        last_login_at=user.last_login_at,
    )
