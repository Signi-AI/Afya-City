import uuid
from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import MagicMock

import pyotp
import pytest
import redis
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import engine, get_db
from app.core.rate_limit import (
    AuthRateLimiter,
    build_totp_rate_limit_key,
    get_auth_rate_limiter,
)
from app.core.security import (
    TOKEN_TYPE_ACCESS,
    TOKEN_TYPE_MFA_CHALLENGE,
    SecretDecryptionError,
    TokenError,
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
    verify_totp_code,
)
from app.main import app
from app.models.auth import Role, User
from scripts import create_admin as create_admin_script
from scripts.create_admin import create_admin_user
from scripts.seed_roles import CANONICAL_ROLES, seed_roles

TEST_SECRET_KEY = "synthetic-test-jwt-secret-key-with-at-least-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


@pytest.fixture(autouse=True)
def configure_test_auth_settings(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", TEST_FERNET_KEY)
    monkeypatch.setenv("AUTH_RATE_LIMIT_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("AUTH_RATE_LIMIT_WINDOW_SECONDS", "900")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    connection = engine.connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        seed_roles(session)
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


def _clear_rate_limit_keys(redis_client: redis.Redis) -> None:
    keys = list(redis_client.scan_iter(match="auth_rl:*"))
    if keys:
        redis_client.delete(*keys)


@pytest.fixture
def redis_client() -> Generator[redis.Redis, None, None]:
    client = redis.Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )
    _clear_rate_limit_keys(client)
    yield client
    _clear_rate_limit_keys(client)


@pytest.fixture
def rate_limiter(redis_client: redis.Redis) -> AuthRateLimiter:
    return AuthRateLimiter(redis_client=redis_client, max_attempts=5, window_seconds=900)


@pytest.fixture
def auth_client(
    db_session: Session,
    rate_limiter: AuthRateLimiter,
) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_rate_limiter] = lambda: rate_limiter
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def _create_user(
    db: Session,
    *,
    role_key: str,
    username: str,
    email: str,
    password: str,
    full_name: str = "Synthetic Test User",
    is_active: bool = True,
    totp_enabled: bool = False,
    totp_secret: str | None = None,
) -> User:
    role = db.query(Role).filter(Role.key == role_key).one()
    user = User(
        username=username,
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        role_id=role.id,
        facility_id=None,
        totp_secret_encrypted=encrypt_secret(totp_secret) if totp_secret else None,
        totp_enabled=totp_enabled,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    return user


def test_argon2_password_hashing_and_verification() -> None:
    hashed = hash_password("SyntheticPass!2026")
    assert hashed.startswith("$argon2id$")
    assert verify_password("SyntheticPass!2026", hashed) is True
    assert verify_password("WrongPassword!2026", hashed) is False
    assert verify_password("SyntheticPass!2026", "not-a-valid-hash") is False


def test_fernet_secret_encryption_roundtrip_and_tamper_rejection() -> None:
    secret = pyotp.random_base32()
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert decrypt_secret(encrypted) == secret

    with pytest.raises(SecretDecryptionError):
        decrypt_secret("tampered-ciphertext")


def test_jwt_token_type_boundaries_expiry_and_short_secret_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = uuid.uuid4()
    access_token, access_ttl = create_access_token(user_id=user_id, role_key="lab_tech")
    assert access_ttl == 480 * 60
    decoded = decode_token(access_token, expected_types={TOKEN_TYPE_ACCESS})
    assert decoded["sub"] == str(user_id)
    assert decoded["token_type"] == TOKEN_TYPE_ACCESS

    with pytest.raises(TokenError):
        decode_token(access_token, expected_types={TOKEN_TYPE_MFA_CHALLENGE})

    expired_token, _ = create_mfa_challenge_token(
        user_id=user_id,
        role_key="admin",
        expires_minutes=-1,
    )
    with pytest.raises(TokenError):
        decode_token(expired_token, expected_types={TOKEN_TYPE_MFA_CHALLENGE})

    monkeypatch.setenv("SECRET_KEY", "too-short")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        create_access_token(user_id=user_id, role_key="lab_tech")


def test_seed_roles_is_idempotent_and_matches_canonical_matrix(db_session: Session) -> None:
    second_run = seed_roles(db_session)
    assert second_run == {"created": 0, "updated": 0, "unchanged": len(CANONICAL_ROLES)}

    roles_by_key = {role.key: role for role in db_session.query(Role).all()}
    assert set(roles_by_key.keys()) == {
        "lab_tech",
        "lab_supervisor",
        "facility_manager",
        "cmoh",
        "city_health_staff",
        "clinician",
        "admin",
        "evaluator",
    }
    assert {k for k, r in roles_by_key.items() if r.requires_totp} == {"admin", "cmoh"}
    assert {k for k, r in roles_by_key.items() if r.is_facility_scoped} == {
        "lab_tech",
        "lab_supervisor",
        "facility_manager",
    }


def _clear_existing_admin_assignments(db: Session) -> None:
    admin_role = db.query(Role).filter(Role.key == "admin").one_or_none()
    if admin_role is None:
        return
    fallback_role = db.query(Role).filter(Role.key == "lab_tech").one_or_none()
    if fallback_role is None:
        seed_roles(db)
        fallback_role = db.query(Role).filter(Role.key == "lab_tech").one()
    db.query(User).filter(User.role_id == admin_role.id).update(
        {User.role_id: fallback_role.id},
        synchronize_session=False,
    )
    db.flush()


def test_create_admin_script_bootstraps_and_enforces_guards(db_session: Session) -> None:
    _clear_existing_admin_assignments(db_session)
    admin = create_admin_user(
        db_session,
        username="mbeya_admin",
        email="Admin@Example.Org",
        full_name="Mbeya Synthetic Admin",
        password="StrongAdminPassword!2026",
    )
    assert admin.email == "admin@example.org"
    assert admin.totp_enabled is False
    assert admin.is_active is True
    assert verify_password("StrongAdminPassword!2026", admin.password_hash) is True

    with pytest.raises(ValueError, match="already exists"):
        create_admin_user(
            db_session,
            username="second_admin",
            email="second@example.org",
            full_name="Second Admin",
            password="StrongAdminPassword!2026",
        )

    second_admin = create_admin_user(
        db_session,
        username="second_admin",
        email="second@example.org",
        full_name="Second Admin",
        password="StrongAdminPassword!2026",
        allow_additional=True,
    )
    assert second_admin.username == "second_admin"

    with pytest.raises(ValueError, match="username or email"):
        create_admin_user(
            db_session,
            username="MBEYA_ADMIN",
            email="third@example.org",
            full_name="Duplicate Admin",
            password="StrongAdminPassword!2026",
            allow_additional=True,
        )

    with pytest.raises(ValueError, match="between 12 and 255"):
        create_admin_user(
            db_session,
            username="weak_admin",
            email="weak@example.org",
            full_name="Weak Admin",
            password="short",
            allow_additional=True,
        )

    with pytest.raises(ValueError, match="between 12 and 255"):
        create_admin_user(
            db_session,
            username="oversized_pw_admin",
            email="oversized@example.org",
            full_name="Oversized Password Admin",
            password="A" * 256,
            allow_additional=True,
        )

    with pytest.raises(ValueError, match="valid email"):
        create_admin_user(
            db_session,
            username="bad_email_admin",
            email="not-an-email",
            full_name="Bad Email Admin",
            password="StrongAdminPassword!2026",
            allow_additional=True,
        )


def test_create_admin_requires_seeded_admin_role() -> None:
    connection = engine.connect()
    outer_transaction = connection.begin()
    empty_session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        _clear_existing_admin_assignments(empty_session)
        empty_session.query(Role).filter(Role.key == "admin").delete()
        empty_session.flush()
        with pytest.raises(ValueError, match="Role 'admin' not found"):
            create_admin_user(
                empty_session,
                username="missing_role_admin",
                email="missing.role@example.org",
                full_name="Missing Role Admin",
                password="StrongAdminPassword!2026",
            )
    finally:
        empty_session.close()
        outer_transaction.rollback()
        connection.close()


def test_login_case_insensitive_username_and_email_for_optional_totp_role(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user(
        db_session,
        role_key="lab_tech",
        username="labtech_mbeya",
        email="labtech.mbeya@synthetic.local",
        password="LabTechPassword!2026",
    )
    assert user.last_login_at is None

    username_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "  LABTECH_MBEYA ", "password": "LabTechPassword!2026"},
    )
    assert username_resp.status_code == 200
    body = username_resp.json()
    assert body["mfa_required"] is False
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str) and body["access_token"]
    assert body["expires_in"] == 480 * 60

    db_session.refresh(user)
    assert user.last_login_at is not None

    email_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "LabTech.Mbeya@SYNTHETIC.LOCAL", "password": "LabTechPassword!2026"},
    )
    assert email_resp.status_code == 200
    access_token = email_resp.json()["access_token"]

    me_resp = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    me_body = me_resp.json()
    assert me_body["id"] == str(user.id)
    assert me_body["username"] == "labtech_mbeya"
    assert me_body["role_key"] == "lab_tech"
    assert me_body["requires_totp"] is False
    assert me_body["totp_enabled"] is False

    logout_resp = auth_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"status": "logged_out"}


def test_login_invalid_credentials_and_inactive_user_rules(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    _create_user(
        db_session,
        role_key="lab_tech",
        username="disabled_tech",
        email="disabled@synthetic.local",
        password="DisabledUserPass!2026",
        is_active=False,
    )

    unknown_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "nonexistent@synthetic.local", "password": "SomePassword!2026"},
    )
    assert unknown_resp.status_code == 401

    wrong_pw_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "disabled_tech", "password": "WrongPassword!2026"},
    )
    assert wrong_pw_resp.status_code == 401

    inactive_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "disabled_tech", "password": "DisabledUserPass!2026"},
    )
    assert inactive_resp.status_code == 403


@pytest.mark.parametrize("role_key", ["admin", "cmoh"])
def test_mandatory_totp_flow_for_admin_and_cmoh(
    role_key: str,
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user(
        db_session,
        role_key=role_key,
        username=f"{role_key}_user",
        email=f"{role_key}@synthetic.local",
        password="PrivilegedPassword!2026",
    )

    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": f"{role_key}_user", "password": "PrivilegedPassword!2026"},
    )
    assert login_resp.status_code == 200
    login_body = login_resp.json()
    assert login_body["mfa_required"] is True
    assert login_body["totp_enrolled"] is False
    assert login_body["token_type"] == "mfa_challenge"
    assert login_body["expires_in"] == 10 * 60
    mfa_token = login_body["mfa_token"]
    mfa_headers = {"Authorization": f"Bearer {mfa_token}"}

    assert auth_client.get("/api/v1/auth/me", headers=mfa_headers).status_code == 401
    assert auth_client.post("/api/v1/auth/logout", headers=mfa_headers).status_code == 401

    verify_before_setup = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": "123456"},
    )
    assert verify_before_setup.status_code == 400

    setup_resp = auth_client.post("/api/v1/auth/totp/setup", headers=mfa_headers)
    assert setup_resp.status_code == 200
    setup_body = setup_resp.json()
    secret = setup_body["secret"]
    assert secret in setup_body["provisioning_uri"]
    assert "AfyaCity" in setup_body["provisioning_uri"]

    db_session.refresh(user)
    assert user.totp_secret_encrypted is not None
    assert user.totp_secret_encrypted != secret
    assert decrypt_secret(user.totp_secret_encrypted) == secret
    assert user.totp_enabled is False

    bad_format_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": "12ab"},
    )
    assert bad_format_resp.status_code == 422

    valid_code = pyotp.TOTP(secret).now()
    wrong_code = "000000" if valid_code != "000000" else "999999"
    wrong_otp_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": wrong_code},
    )
    assert wrong_otp_resp.status_code == 401
    db_session.refresh(user)
    assert user.totp_enabled is False

    verify_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": valid_code},
    )
    assert verify_resp.status_code == 200
    verify_body = verify_resp.json()
    assert verify_body["token_type"] == "bearer"
    assert verify_body["expires_in"] == 480 * 60
    access_token = verify_body["access_token"]

    db_session.refresh(user)
    assert user.totp_enabled is True
    assert user.last_login_at is not None

    me_resp = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    me_body = me_resp.json()
    assert me_body["role_key"] == role_key
    assert me_body["requires_totp"] is True
    assert me_body["totp_enabled"] is True


def test_totp_setup_refuses_overwriting_enabled_secret_with_mfa_challenge(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    original_secret = pyotp.random_base32()
    admin = _create_user(
        db_session,
        role_key="admin",
        username="enrolled_admin",
        email="enrolled.admin@synthetic.local",
        password="EnrolledAdminPass!2026",
        totp_enabled=True,
        totp_secret=original_secret,
    )
    original_encrypted = admin.totp_secret_encrypted

    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "enrolled_admin", "password": "EnrolledAdminPass!2026"},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["mfa_required"] is True
    assert body["totp_enrolled"] is True
    mfa_headers = {"Authorization": f"Bearer {body['mfa_token']}"}

    overwrite_resp = auth_client.post("/api/v1/auth/totp/setup", headers=mfa_headers)
    assert overwrite_resp.status_code == 403

    db_session.refresh(admin)
    assert admin.totp_secret_encrypted == original_encrypted
    assert admin.totp_enabled is True


def test_optional_totp_enrollment_upgrades_future_logins_to_mfa(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    _create_user(
        db_session,
        role_key="lab_tech",
        username="opt_totp_tech",
        email="opt.totp@synthetic.local",
        password="OptionalTotpPass!2026",
    )

    first_login = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "opt_totp_tech", "password": "OptionalTotpPass!2026"},
    )
    assert first_login.status_code == 200
    assert first_login.json()["mfa_required"] is False
    access_headers = {"Authorization": f"Bearer {first_login.json()['access_token']}"}

    setup_resp = auth_client.post("/api/v1/auth/totp/setup", headers=access_headers)
    assert setup_resp.status_code == 200
    secret = setup_resp.json()["secret"]

    verify_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=access_headers,
        json={"code": pyotp.TOTP(secret).now()},
    )
    assert verify_resp.status_code == 200

    second_login = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "opt_totp_tech", "password": "OptionalTotpPass!2026"},
    )
    assert second_login.status_code == 200
    assert second_login.json()["mfa_required"] is True
    assert second_login.json()["totp_enrolled"] is True


def test_deactivated_user_rejected_on_existing_tokens_and_missing_headers_return_401(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    tech = _create_user(
        db_session,
        role_key="lab_tech",
        username="active_then_disabled",
        email="active.disabled@synthetic.local",
        password="ActiveDisabledPass!2026",
    )
    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "active_then_disabled", "password": "ActiveDisabledPass!2026"},
    )
    access_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    tech.is_active = False
    db_session.flush()

    assert auth_client.get("/api/v1/auth/me", headers=access_headers).status_code == 403
    assert auth_client.post("/api/v1/auth/logout", headers=access_headers).status_code == 403
    assert auth_client.post("/api/v1/auth/totp/setup", headers=access_headers).status_code == 403
    assert (
        auth_client.post(
            "/api/v1/auth/totp/verify",
            headers=access_headers,
            json={"code": "123456"},
        ).status_code
        == 403
    )

    for method, path in (
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/totp/setup"),
    ):
        assert auth_client.request(method, path).status_code == 401
        bad_token_resp = auth_client.request(
            method,
            path,
            headers={"Authorization": "Bearer bad.token"},
        )
        assert bad_token_resp.status_code == 401
        assert (
            auth_client.request(method, path, headers={"Authorization": "Basic abc"}).status_code
            == 401
        )


def test_promoted_user_without_totp_blocked_from_access_token_endpoints(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user(
        db_session,
        role_key="lab_tech",
        username="promoted_user",
        email="promoted@synthetic.local",
        password="PromotedUserPass!2026",
    )
    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "promoted_user", "password": "PromotedUserPass!2026"},
    )
    access_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    cmoh_role = db_session.query(Role).filter(Role.key == "cmoh").one()
    user.role_id = cmoh_role.id
    db_session.flush()
    db_session.expire(user, ["role"])

    assert auth_client.get("/api/v1/auth/me", headers=access_headers).status_code == 403


def test_login_rate_limit_returns_429_with_retry_after_and_resets_on_success(
    db_session: Session,
    redis_client: redis.Redis,
) -> None:
    _create_user(
        db_session,
        role_key="lab_tech",
        username="rl_user_one",
        email="rl.one@synthetic.local",
        password="RateLimitPass!2026",
    )
    _create_user(
        db_session,
        role_key="lab_tech",
        username="rl_user_two",
        email="rl.two@synthetic.local",
        password="RateLimitPass!2026",
    )

    strict_limiter = AuthRateLimiter(redis_client=redis_client, max_attempts=3, window_seconds=120)

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_rate_limiter] = lambda: strict_limiter
    try:
        with TestClient(app) as client:
            for _ in range(2):
                resp = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "rl_user_one", "password": "WrongPassword!"},
                )
                assert resp.status_code == 401

            # A valid login before hitting threshold must succeed and clear failure count.
            ok_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "rl_user_one", "password": "RateLimitPass!2026"},
            )
            assert ok_resp.status_code == 200

            for _ in range(3):
                resp = client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "rl_user_one", "password": "WrongPassword!"},
                )
                assert resp.status_code == 401

            # Even the correct password is now blocked with 429 + Retry-After.
            blocked_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "rl_user_one", "password": "RateLimitPass!2026"},
            )
            assert blocked_resp.status_code == 429
            retry_after = int(blocked_resp.headers["Retry-After"])
            assert 1 <= retry_after <= 120

            # A different identifier from the same client IP is not locked out.
            other_user_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "rl_user_two", "password": "RateLimitPass!2026"},
            )
            assert other_user_resp.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_totp_verify_rate_limit_returns_429_with_retry_after_and_resets_on_success(
    db_session: Session,
    redis_client: redis.Redis,
) -> None:
    secret = pyotp.random_base32()
    _create_user(
        db_session,
        role_key="cmoh",
        username="rl_cmoh",
        email="rl.cmoh@synthetic.local",
        password="CmohRateLimitPass!2026",
        totp_enabled=True,
        totp_secret=secret,
    )
    strict_limiter = AuthRateLimiter(redis_client=redis_client, max_attempts=3, window_seconds=120)

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_rate_limiter] = lambda: strict_limiter
    try:
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "rl_cmoh", "password": "CmohRateLimitPass!2026"},
            )
            mfa_headers = {"Authorization": f"Bearer {login_resp.json()['mfa_token']}"}

            valid_code = pyotp.TOTP(secret).now()
            wrong_code = "000000" if valid_code != "000000" else "999999"

            for _ in range(2):
                resp = client.post(
                    "/api/v1/auth/totp/verify",
                    headers=mfa_headers,
                    json={"code": wrong_code},
                )
                assert resp.status_code == 401

            # Succeeding before reaching the threshold resets the failure counter.
            ok_resp = client.post(
                "/api/v1/auth/totp/verify",
                headers=mfa_headers,
                json={"code": valid_code},
            )
            assert ok_resp.status_code == 200

            for _ in range(3):
                resp = client.post(
                    "/api/v1/auth/totp/verify",
                    headers=mfa_headers,
                    json={"code": wrong_code},
                )
                assert resp.status_code == 401

            blocked_resp = client.post(
                "/api/v1/auth/totp/verify",
                headers=mfa_headers,
                json={"code": valid_code},
            )
            assert blocked_resp.status_code == 429
            retry_after = int(blocked_resp.headers["Retry-After"])
            assert 1 <= retry_after <= 120
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("role_key", ["admin", "lab_tech"])
def test_totp_setup_refuses_overwriting_enabled_secret_with_access_token(
    role_key: str,
    auth_client: TestClient,
    db_session: Session,
) -> None:
    original_secret = pyotp.random_base32()
    user = _create_user(
        db_session,
        role_key=role_key,
        username=f"enrolled_{role_key}",
        email=f"enrolled.{role_key}@synthetic.local",
        password="EnrolledUserPass!2026",
        totp_enabled=True,
        totp_secret=original_secret,
    )
    original_encrypted = user.totp_secret_encrypted

    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": f"enrolled_{role_key}", "password": "EnrolledUserPass!2026"},
    )
    assert login_resp.status_code == 200
    mfa_headers = {"Authorization": f"Bearer {login_resp.json()['mfa_token']}"}
    verify_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": pyotp.TOTP(original_secret).now()},
    )
    assert verify_resp.status_code == 200
    access_headers = {"Authorization": f"Bearer {verify_resp.json()['access_token']}"}

    overwrite_resp = auth_client.post("/api/v1/auth/totp/setup", headers=access_headers)
    assert overwrite_resp.status_code == 409

    db_session.refresh(user)
    assert user.totp_enabled is True
    assert user.totp_secret_encrypted == original_encrypted

    me_resp = auth_client.get("/api/v1/auth/me", headers=access_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["totp_enabled"] is True


def test_totp_setup_can_be_restarted_before_verification(
    auth_client: TestClient,
    db_session: Session,
) -> None:
    _create_user(
        db_session,
        role_key="admin",
        username="retry_setup_admin",
        email="retry.setup@synthetic.local",
        password="RetrySetupPass!2026",
    )
    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "retry_setup_admin", "password": "RetrySetupPass!2026"},
    )
    mfa_headers = {"Authorization": f"Bearer {login_resp.json()['mfa_token']}"}

    first_setup = auth_client.post("/api/v1/auth/totp/setup", headers=mfa_headers)
    second_setup = auth_client.post("/api/v1/auth/totp/setup", headers=mfa_headers)
    assert first_setup.status_code == 200
    assert second_setup.status_code == 200
    second_secret = second_setup.json()["secret"]
    assert second_secret != first_setup.json()["secret"]

    verify_resp = auth_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": pyotp.TOTP(second_secret).now()},
    )
    assert verify_resp.status_code == 200


def test_totp_verify_rejects_non_ascii_digits_without_consuming_rate_limit(
    auth_client: TestClient,
    db_session: Session,
    redis_client: redis.Redis,
) -> None:
    secret = pyotp.random_base32()
    user = _create_user(
        db_session,
        role_key="admin",
        username="unicode_otp_admin",
        email="unicode.otp@synthetic.local",
        password="UnicodeOtpPass!2026",
        totp_enabled=True,
        totp_secret=secret,
    )
    assert verify_totp_code(secret, "\u0661\u0662\u0663\u0664\u0665\u0666") is False
    assert verify_totp_code(secret, "\u00b2" * 6) is False

    login_resp = auth_client.post(
        "/api/v1/auth/login",
        json={"identifier": "unicode_otp_admin", "password": "UnicodeOtpPass!2026"},
    )
    mfa_headers = {"Authorization": f"Bearer {login_resp.json()['mfa_token']}"}

    for invalid_code in ("\u0661\u0662\u0663\u0664\u0665\u0666", "\u00b2" * 6):
        resp = auth_client.post(
            "/api/v1/auth/totp/verify",
            headers=mfa_headers,
            json={"code": invalid_code},
        )
        assert resp.status_code == 422

    assert redis_client.get(build_totp_rate_limit_key(user.id)) is None


def test_rate_limiter_reuses_redis_pool_and_validates_bounds() -> None:
    limiter_a = get_auth_rate_limiter()
    limiter_b = get_auth_rate_limiter()
    assert limiter_a is limiter_b
    assert limiter_a._get_client().connection_pool is limiter_b._get_client().connection_pool

    with pytest.raises(ValueError, match="max_attempts"):
        AuthRateLimiter(max_attempts=0)
    with pytest.raises(ValueError, match="window_seconds"):
        AuthRateLimiter(window_seconds=0)

    for invalid_kwargs in (
        {"access_token_expire_minutes": 0},
        {"mfa_challenge_expire_minutes": 0},
        {"auth_rate_limit_max_attempts": 0},
        {"auth_rate_limit_window_seconds": 0},
    ):
        with pytest.raises(ValidationError):
            Settings(**invalid_kwargs)


def test_rate_limiter_fails_open_on_redis_outage(
    db_session: Session,
) -> None:
    _create_user(
        db_session,
        role_key="lab_tech",
        username="outage_tech",
        email="outage.tech@synthetic.local",
        password="OutageUserPass!2026",
    )
    broken_redis = MagicMock(spec=redis.Redis)
    broken_redis.get.side_effect = redis.ConnectionError("Redis offline")
    broken_redis.eval.side_effect = redis.ConnectionError("Redis offline")
    broken_redis.delete.side_effect = redis.ConnectionError("Redis offline")
    outage_limiter = AuthRateLimiter(redis_client=broken_redis, max_attempts=3, window_seconds=60)

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_rate_limiter] = lambda: outage_limiter
    try:
        with TestClient(app) as client:
            bad_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "outage_tech", "password": "WrongPassword!"},
            )
            assert bad_resp.status_code == 401

            ok_resp = client.post(
                "/api/v1/auth/login",
                json={"identifier": "outage_tech", "password": "OutageUserPass!2026"},
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["mfa_required"] is False
    finally:
        app.dependency_overrides.clear()


def test_create_admin_cli_main_flags_interactive_prompt_and_errors(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _clear_existing_admin_assignments(db_session)

    @contextmanager
    def fake_session_local() -> Generator[Session, None, None]:
        yield db_session

    monkeypatch.setattr("app.core.db.SessionLocal", fake_session_local)

    exit_code = create_admin_script.main(
        [
            "--username",
            "cli_admin_one",
            "--email",
            "cli.one@example.org",
            "--full-name",
            "CLI Admin One",
            "--password",
            "StrongCliAdmin!2026",
        ]
    )
    assert exit_code == 0
    assert "Created admin user 'cli_admin_one'" in capsys.readouterr().out

    # Guard refuses second admin without --allow-additional.
    blocked_exit = create_admin_script.main(
        [
            "--username",
            "cli_admin_two",
            "--email",
            "cli.two@example.org",
            "--full-name",
            "CLI Admin Two",
            "--password",
            "StrongCliAdmin!2026",
        ]
    )
    assert blocked_exit == 1
    assert "already exists" in capsys.readouterr().err

    # Interactive prompt rejects mismatched confirmation passwords.
    mismatch_inputs = iter(["StrongCliAdmin!2026", "DifferentPass!2026"])
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": next(mismatch_inputs))
    mismatch_exit = create_admin_script.main(
        [
            "--username",
            "cli_admin_two",
            "--email",
            "cli.two@example.org",
            "--full-name",
            "CLI Admin Two",
            "--allow-additional",
        ]
    )
    assert mismatch_exit == 1
    assert "do not match" in capsys.readouterr().err

    # Interactive prompt succeeds when both entries match.
    matching_inputs = iter(["StrongCliAdmin!2026", "StrongCliAdmin!2026"])
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": next(matching_inputs))
    interactive_exit = create_admin_script.main(
        [
            "--username",
            "cli_admin_two",
            "--email",
            "cli.two@example.org",
            "--full-name",
            "CLI Admin Two",
            "--allow-additional",
        ]
    )
    assert interactive_exit == 0
    assert "Created admin user 'cli_admin_two'" in capsys.readouterr().out

    # IntegrityError during commit rolls back cleanly and exits with code 1.
    mock_db = MagicMock(spec=Session)
    mock_db.commit.side_effect = IntegrityError("INSERT", {}, Exception("duplicate"))

    @contextmanager
    def failing_session_local() -> Generator[MagicMock, None, None]:
        yield mock_db

    monkeypatch.setattr("app.core.db.SessionLocal", failing_session_local)
    monkeypatch.setattr(
        create_admin_script,
        "create_admin_user",
        lambda *_args, **_kwargs: MagicMock(username="race_admin", email="race@example.org"),
    )
    integrity_exit = create_admin_script.main(
        [
            "--username",
            "race_admin",
            "--email",
            "race@example.org",
            "--full-name",
            "Race Admin",
            "--password",
            "StrongCliAdmin!2026",
            "--allow-additional",
        ]
    )
    assert integrity_exit == 1
    mock_db.rollback.assert_called_once()
    assert "already exists" in capsys.readouterr().err
