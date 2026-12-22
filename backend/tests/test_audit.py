import json
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
import redis
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import engine, get_db
from app.core.rate_limit import AuthRateLimiter, get_auth_rate_limiter
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.auth import Role, User
from app.models.facility import Facility
from app.models.governance import AuditLog
from app.services.audit import (
    AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE,
    AUDIT_ACTION_LOGIN_FAILED,
    AUDIT_ACTION_LOGIN_MFA_CHALLENGE,
    AUDIT_ACTION_LOGIN_SUCCESS,
    AUDIT_ACTION_LOGOUT,
    AUDIT_ACTION_TOTP_SETUP,
    AUDIT_ACTION_TOTP_VERIFY_FAILED,
    AUDIT_ACTION_TOTP_VERIFY_SUCCESS,
    AUDIT_ACTION_USER_CREATED,
    AUDIT_ACTION_USER_TOTP_RESET,
    AUDIT_ACTION_USER_UPDATED,
    sanitize_audit_metadata,
)
from scripts.seed_roles import seed_roles

TEST_SECRET_KEY = "synthetic-audit-test-jwt-secret-key-at-least-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


@pytest.fixture(autouse=True)
def configure_audit_test_settings(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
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


@pytest.fixture
def audit_client(db_session: Session) -> Generator[TestClient, None, None]:
    redis_client = redis.Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )
    limiter = AuthRateLimiter(redis_client=redis_client, max_attempts=5, window_seconds=900)

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_rate_limiter] = lambda: limiter
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        keys = list(redis_client.scan_iter(match="auth_rl:*"))
        if keys:
            redis_client.delete(*keys)


def _create_facility(db: Session, code_suffix: str) -> Facility:
    facility = Facility(
        code=f"SYN-AUD-{code_suffix}",
        name=f"Synthetic Audit Facility {code_suffix}",
        facility_type="health_centre",
        ward="Ruanda",
        is_pilot=True,
        is_active=True,
    )
    db.add(facility)
    db.flush()
    return facility


def _create_user_and_token(
    db: Session,
    *,
    role_key: str,
    username: str,
    password: str = "SyntheticPassword123!",
    facility_id: uuid.UUID | None = None,
    is_active: bool = True,
    totp_enabled: bool = True,
) -> tuple[User, dict[str, str]]:
    role = db.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        username=username,
        email=f"{username}@example.org",
        full_name=f"Audit {username}",
        password_hash=hash_password(password),
        role_id=role.id,
        facility_id=facility_id,
        totp_enabled=totp_enabled if role.requires_totp else False,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    token, _ = create_access_token(
        user_id=user.id,
        role_key=role.key,
        facility_id=facility_id,
    )
    return user, {"Authorization": f"Bearer {token}"}


def test_sanitize_audit_metadata_strips_secrets_and_pii() -> None:
    fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJl"
    raw_metadata = {
        "role_key": "admin",
        "password": "NeverLogThisPassword!",
        "totp_secret": "JBSWY3DPEHPK3PXP",
        "access_token": fake_jwt,
        "code": "123456",
        "patient_name": "Synthetic Hidden Person",
        "phone": "+255700000000",
        "lab_number": "SYN-LAB-999",
        "nested": {
            "ok_field": "kept",
            "authorization_header": f"Bearer {fake_jwt}",
            "provisioning_uri": "otpauth://totp/AfyaCity:admin@example.org?secret=ABC",
        },
        "auth_value": f"Bearer {fake_jwt}",
        "uri_value": "otpauth://totp/AfyaCity:user@example.org?secret=XYZ",
        "jwt_value": fake_jwt,
    }

    sanitized = sanitize_audit_metadata(raw_metadata)
    assert sanitized is not None
    serialized = json.dumps(sanitized)

    assert sanitized["role_key"] == "admin"
    assert sanitized["nested"] == {"ok_field": "kept"}
    assert sanitized["auth_value"] == "[REDACTED]"
    assert sanitized["uri_value"] == "[REDACTED]"
    assert sanitized["jwt_value"] == "[REDACTED]"

    for forbidden_value in (
        "NeverLogThisPassword!",
        "JBSWY3DPEHPK3PXP",
        fake_jwt,
        "123456",
        "Synthetic Hidden Person",
        "+255700000000",
        "SYN-LAB-999",
        "otpauth://",
    ):
        assert forbidden_value not in serialized


def test_auth_lifecycle_records_immutable_secret_free_audit_logs(
    audit_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "01")
    tech_password = "TechLoginSecret!2026"
    admin_password = "AdminLoginSecret!2026"

    tech, _ = _create_user_and_token(
        db_session,
        role_key="lab_tech",
        username="aud_tech",
        password=tech_password,
        facility_id=facility.id,
    )
    inactive_user, _ = _create_user_and_token(
        db_session,
        role_key="lab_tech",
        username="aud_inactive",
        password=tech_password,
        facility_id=facility.id,
        is_active=False,
    )
    admin, _ = _create_user_and_token(
        db_session,
        role_key="admin",
        username="aud_admin",
        password=admin_password,
        totp_enabled=False,
    )

    assert (
        audit_client.post(
            "/api/v1/auth/login",
            json={"identifier": "missing_user", "password": "WrongPassword!"},
        ).status_code
        == 401
    )
    assert (
        audit_client.post(
            "/api/v1/auth/login",
            json={"identifier": "aud_tech", "password": "WrongPassword!"},
        ).status_code
        == 401
    )
    assert (
        audit_client.post(
            "/api/v1/auth/login",
            json={"identifier": "aud_inactive", "password": tech_password},
        ).status_code
        == 403
    )

    tech_login = audit_client.post(
        "/api/v1/auth/login",
        json={"identifier": "aud_tech", "password": tech_password},
    )
    assert tech_login.status_code == 200
    tech_token = tech_login.json()["access_token"]
    assert (
        audit_client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {tech_token}"},
        ).status_code
        == 200
    )

    admin_login = audit_client.post(
        "/api/v1/auth/login",
        json={"identifier": "aud_admin", "password": admin_password},
    )
    assert admin_login.status_code == 200
    mfa_token = admin_login.json()["mfa_token"]
    mfa_headers = {"Authorization": f"Bearer {mfa_token}"}

    setup_resp = audit_client.post("/api/v1/auth/totp/setup", headers=mfa_headers)
    assert setup_resp.status_code == 200
    totp_secret = setup_resp.json()["secret"]
    provisioning_uri = setup_resp.json()["provisioning_uri"]

    bad_verify = audit_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": "000000"},
    )
    assert bad_verify.status_code == 401

    valid_code = pyotp.TOTP(totp_secret).now()
    good_verify = audit_client.post(
        "/api/v1/auth/totp/verify",
        headers=mfa_headers,
        json={"code": valid_code},
    )
    assert good_verify.status_code == 200
    admin_token = good_verify.json()["access_token"]

    logs = db_session.scalars(select(AuditLog)).all()
    actions = {entry.action for entry in logs}
    for expected_action in (
        AUDIT_ACTION_LOGIN_FAILED,
        AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE,
        AUDIT_ACTION_LOGIN_SUCCESS,
        AUDIT_ACTION_LOGOUT,
        AUDIT_ACTION_LOGIN_MFA_CHALLENGE,
        AUDIT_ACTION_TOTP_SETUP,
        AUDIT_ACTION_TOTP_VERIFY_FAILED,
        AUDIT_ACTION_TOTP_VERIFY_SUCCESS,
    ):
        assert expected_action in actions

    assert any(
        entry.action == AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE
        and entry.actor_user_id == inactive_user.id
        for entry in logs
    )
    assert any(
        entry.action == AUDIT_ACTION_LOGIN_SUCCESS and entry.actor_user_id == tech.id
        for entry in logs
    )
    assert any(
        entry.action == AUDIT_ACTION_TOTP_VERIFY_SUCCESS and entry.actor_user_id == admin.id
        for entry in logs
    )

    combined_metadata = json.dumps([entry.metadata_json for entry in logs])
    for secret_value in (
        tech_password,
        admin_password,
        "WrongPassword!",
        tech_token,
        mfa_token,
        admin_token,
        totp_secret,
        provisioning_uri,
        valid_code,
        "000000",
    ):
        assert secret_value not in combined_metadata


def test_user_management_records_audit_events_without_secrets(
    audit_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "02")
    admin, admin_headers = _create_user_and_token(
        db_session, role_key="admin", username="aud_mgr_admin"
    )
    created_password = "CreatedUserSecret!2026"

    create_resp = audit_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "aud_created_tech",
            "email": "aud.created@example.org",
            "full_name": "Audit Created Tech",
            "password": created_password,
            "role_key": "lab_tech",
            "facility_id": str(facility.id),
        },
    )
    assert create_resp.status_code == 201
    created_user_id = create_resp.json()["id"]

    patch_resp = audit_client.patch(
        f"/api/v1/users/{created_user_id}",
        headers=admin_headers,
        json={"full_name": "Updated Audit Name", "reset_totp": True},
    )
    assert patch_resp.status_code == 200

    logs = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == created_user_id)
    ).all()
    actions = {entry.action for entry in logs}
    assert AUDIT_ACTION_USER_CREATED in actions
    assert AUDIT_ACTION_USER_UPDATED in actions
    assert AUDIT_ACTION_USER_TOTP_RESET in actions
    assert all(entry.actor_user_id == admin.id for entry in logs)
    assert created_password not in json.dumps([entry.metadata_json for entry in logs])


def test_audit_logs_api_rbac_filters_empty_and_immutability(
    audit_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "03")
    admin, admin_headers = _create_user_and_token(
        db_session, role_key="admin", username="aud_api_admin"
    )
    _, eval_headers = _create_user_and_token(
        db_session, role_key="evaluator", username="aud_api_eval"
    )

    for role_key in (
        "lab_tech",
        "lab_supervisor",
        "facility_manager",
        "cmoh",
        "city_health_staff",
        "clinician",
    ):
        assigned_facility_id = (
            facility.id
            if role_key in {"lab_tech", "lab_supervisor", "facility_manager"}
            else None
        )
        _, headers = _create_user_and_token(
            db_session,
            role_key=role_key,
            username=f"aud_denied_{role_key}",
            facility_id=assigned_facility_id,
        )
        assert audit_client.get("/api/v1/audit-logs", headers=headers).status_code == 403

    entry = AuditLog(
        actor_user_id=admin.id,
        action="test.facility_event",
        resource_type="facility",
        resource_id=str(facility.id),
        facility_id=facility.id,
        ip_address="127.0.0.1",
        metadata_json={"note": "synthetic"},
    )
    db_session.add(entry)
    db_session.flush()

    for headers in (admin_headers, eval_headers):
        empty_resp = audit_client.get(
            "/api/v1/audit-logs",
            headers=headers,
            params={"search": "non-existent-audit-query-xyz"},
        )
        assert empty_resp.status_code == 200
        assert empty_resp.json()["items"] == []
        assert empty_resp.json()["total"] == 0
        assert empty_resp.json()["total_pages"] == 1
        assert empty_resp.json()["counts"]["all"] >= 1

        filtered_resp = audit_client.get(
            "/api/v1/audit-logs",
            headers=headers,
            params={
                "action": "test.facility_event",
                "resource_type": "facility",
                "facility_id": str(facility.id),
                "actor_user_id": str(admin.id),
                "sort_by": "action",
                "order": "asc",
            },
        )
        assert filtered_resp.status_code == 200
        assert filtered_resp.json()["total"] == 1
        assert filtered_resp.json()["items"][0]["action"] == "test.facility_event"

    now = datetime.now(UTC)
    bad_range = audit_client.get(
        "/api/v1/audit-logs",
        headers=admin_headers,
        params={
            "date_from": (now + timedelta(days=1)).isoformat(),
            "date_to": (now - timedelta(days=1)).isoformat(),
        },
    )
    assert bad_range.status_code == 400

    bad_sort = audit_client.get(
        "/api/v1/audit-logs",
        headers=admin_headers,
        params={"sort_by": "metadata_json"},
    )
    assert bad_sort.status_code == 400

    assert (
        audit_client.post("/api/v1/audit-logs", headers=admin_headers, json={}).status_code == 405
    )
    assert (
        audit_client.put("/api/v1/audit-logs", headers=admin_headers, json={}).status_code == 405
    )
    assert (
        audit_client.patch(
            f"/api/v1/audit-logs/{entry.id}", headers=admin_headers, json={}
        ).status_code
        in {404, 405}
    )
    assert (
        audit_client.delete(f"/api/v1/audit-logs/{entry.id}", headers=admin_headers).status_code
        in {404, 405}
    )
