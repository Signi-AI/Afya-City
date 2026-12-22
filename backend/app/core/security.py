import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
import pyotp
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import get_settings

JWT_ALGORITHM = "HS256"
MIN_JWT_SECRET_BYTES = 32
TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_MFA_CHALLENGE = "mfa_challenge"

_password_hasher = PasswordHash.recommended()


class TokenError(Exception):
    pass


class SecretDecryptionError(Exception):
    pass


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return _password_hasher.verify(plain_password, hashed_password)
    except UnknownHashError:
        return False


@lru_cache(maxsize=1)
def get_dummy_password_hash() -> str:
    return hash_password("afyacity-dummy-timing-guard-password")


def _get_jwt_signing_key() -> str:
    secret_key = get_settings().secret_key
    if len(secret_key.encode("utf-8")) < MIN_JWT_SECRET_BYTES:
        raise RuntimeError(
            f"SECRET_KEY must be at least {MIN_JWT_SECRET_BYTES} bytes for HS256 JWT signing."
        )
    return secret_key


def create_access_token(
    *,
    user_id: uuid.UUID,
    role_key: str,
    facility_id: uuid.UUID | None = None,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    settings = get_settings()
    ttl_minutes = (
        expires_minutes if expires_minutes is not None else settings.access_token_expire_minutes
    )
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "token_type": TOKEN_TYPE_ACCESS,
        "role": role_key,
        "facility_id": str(facility_id) if facility_id is not None else None,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, _get_jwt_signing_key(), algorithm=JWT_ALGORITHM)
    return token, ttl_minutes * 60


def create_mfa_challenge_token(
    *,
    user_id: uuid.UUID,
    role_key: str,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    settings = get_settings()
    ttl_minutes = (
        expires_minutes if expires_minutes is not None else settings.mfa_challenge_expire_minutes
    )
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "token_type": TOKEN_TYPE_MFA_CHALLENGE,
        "role": role_key,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, _get_jwt_signing_key(), algorithm=JWT_ALGORITHM)
    return token, ttl_minutes * 60


def decode_token(token: str, *, expected_types: set[str] | None = None) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            _get_jwt_signing_key(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "token_type"]},
        )
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid or expired authentication token.") from exc

    token_type = payload.get("token_type")
    if not isinstance(token_type, str):
        raise TokenError("Missing token type.")
    if expected_types is not None and token_type not in expected_types:
        raise TokenError("Token type is not permitted for this endpoint.")

    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise TokenError("Invalid token subject.")
    try:
        uuid.UUID(subject)
    except ValueError as exc:
        raise TokenError("Invalid token subject.") from exc

    return payload


def _get_fernet() -> Fernet:
    raw_key = get_settings().file_encryption_key
    try:
        return Fernet(raw_key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise RuntimeError(
            "FILE_ENCRYPTION_KEY must be a valid 32-byte URL-safe base64 Fernet key."
        ) from exc


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise SecretDecryptionError("Encrypted secret could not be decrypted.") from exc


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def build_totp_provisioning_uri(
    *,
    secret: str,
    account_name: str,
    issuer: str | None = None,
) -> str:
    issuer_name = issuer or get_settings().totp_issuer
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=issuer_name)


def verify_totp_code(secret: str, code: str) -> bool:
    normalized = code.strip()
    if len(normalized) != 6 or not (normalized.isascii() and normalized.isdigit()):
        return False
    return bool(pyotp.TOTP(secret).verify(normalized, valid_window=1))
