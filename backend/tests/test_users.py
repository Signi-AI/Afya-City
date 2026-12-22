import uuid
from collections.abc import Generator

import pytest
import redis
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import engine, get_db
from app.core.rate_limit import AuthRateLimiter, get_auth_rate_limiter
from app.core.security import create_access_token, encrypt_secret, hash_password
from app.main import app
from app.models.auth import Role, User
from app.models.facility import Facility
from scripts.seed_roles import seed_roles

TEST_SECRET_KEY = "synthetic-users-test-jwt-secret-key-at-least-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


@pytest.fixture(autouse=True)
def configure_users_test_settings(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", TEST_FERNET_KEY)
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
def users_client(db_session: Session) -> Generator[TestClient, None, None]:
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
        code=f"SYN-USR-{code_suffix}",
        name=f"Synthetic Users Facility {code_suffix}",
        facility_type="hospital",
        ward="Sisimba",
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
    facility_id: uuid.UUID | None = None,
    totp_enabled: bool = True,
    totp_secret_encrypted: str | None = None,
) -> tuple[User, dict[str, str]]:
    role = db.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        username=username,
        email=f"{username}@example.org",
        full_name=f"User {username}",
        password_hash=hash_password("SyntheticPassword123!"),
        role_id=role.id,
        facility_id=facility_id,
        totp_enabled=totp_enabled if role.requires_totp else False,
        totp_secret_encrypted=totp_secret_encrypted,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token, _ = create_access_token(
        user_id=user.id,
        role_key=role.key,
        facility_id=facility_id,
    )
    return user, {"Authorization": f"Bearer {token}"}


def test_admin_creates_users_and_enforces_constraints(
    users_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "01")
    _, admin_headers = _create_user_and_token(db_session, role_key="admin", username="u_admin")

    tech_resp = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "new_lab_tech",
            "email": "NewTech@Example.Org",
            "full_name": "New Lab Tech",
            "password": "StrongPassword123!",
            "role_key": "lab_tech",
            "facility_id": str(facility.id),
        },
    )
    assert tech_resp.status_code == 201
    tech_body = tech_resp.json()
    assert tech_body["username"] == "new_lab_tech"
    assert tech_body["email"] == "newtech@example.org"
    assert tech_body["role_key"] == "lab_tech"
    assert tech_body["facility_id"] == str(facility.id)
    assert "password_hash" not in tech_body
    assert "totp_secret_encrypted" not in tech_body

    login_resp = users_client.post(
        "/api/v1/auth/login",
        json={"identifier": "new_lab_tech", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["mfa_required"] is False

    eval_resp = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "new_evaluator",
            "email": "neweval@example.org",
            "full_name": "New Evaluator",
            "password": "StrongPassword123!",
            "role_key": "evaluator",
        },
    )
    assert eval_resp.status_code == 201
    assert eval_resp.json()["facility_id"] is None

    dup_email_resp = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "another_user",
            "email": "NEWTECH@example.org",
            "full_name": "Dup Email",
            "password": "StrongPassword123!",
            "role_key": "evaluator",
        },
    )
    assert dup_email_resp.status_code == 409

    dup_username_resp = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "NEW_LAB_TECH",
            "email": "unique@example.org",
            "full_name": "Dup Username",
            "password": "StrongPassword123!",
            "role_key": "evaluator",
        },
    )
    assert dup_username_resp.status_code == 409

    missing_facility = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "bad_tech",
            "email": "badtech@example.org",
            "full_name": "Bad Tech",
            "password": "StrongPassword123!",
            "role_key": "lab_tech",
        },
    )
    assert missing_facility.status_code == 400

    bad_role = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "bad_role",
            "email": "badrole@example.org",
            "full_name": "Bad Role",
            "password": "StrongPassword123!",
            "role_key": "unknown_role",
        },
    )
    assert bad_role.status_code == 400

    city_with_facility = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "bad_cmoh",
            "email": "badcmoh@example.org",
            "full_name": "Bad CMOH",
            "password": "StrongPassword123!",
            "role_key": "cmoh",
            "facility_id": str(facility.id),
        },
    )
    assert city_with_facility.status_code == 400

    nonexistent_facility = users_client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "ghost_tech",
            "email": "ghosttech@example.org",
            "full_name": "Ghost Tech",
            "password": "StrongPassword123!",
            "role_key": "lab_tech",
            "facility_id": str(uuid.uuid4()),
        },
    )
    assert nonexistent_facility.status_code == 400


def test_non_admin_roles_forbidden_on_user_endpoints(
    users_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "02")
    target, _ = _create_user_and_token(
        db_session, role_key="lab_tech", username="target_tech", facility_id=facility.id
    )
    _, eval_headers = _create_user_and_token(db_session, role_key="evaluator", username="eval_ro")
    _, cmoh_headers = _create_user_and_token(db_session, role_key="cmoh", username="cmoh_no")
    _, tech_headers = _create_user_and_token(
        db_session, role_key="lab_tech", username="tech_no", facility_id=facility.id
    )

    for headers in (eval_headers, cmoh_headers, tech_headers):
        assert users_client.get("/api/v1/users", headers=headers).status_code == 403
        assert (
            users_client.post(
                "/api/v1/users",
                headers=headers,
                json={
                    "username": "blocked_user",
                    "email": "blocked@example.org",
                    "full_name": "Blocked User",
                    "password": "StrongPassword123!",
                    "role_key": "evaluator",
                },
            ).status_code
            == 403
        )
        assert (
            users_client.patch(
                f"/api/v1/users/{target.id}",
                headers=headers,
                json={"full_name": "Blocked Edit"},
            ).status_code
            == 403
        )


def test_list_users_pagination_filters_empty_and_sort_allowlist(
    users_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "03")
    _, admin_headers = _create_user_and_token(db_session, role_key="admin", username="list_admin")
    _create_user_and_token(
        db_session, role_key="lab_tech", username="list_alpha", facility_id=facility.id
    )
    inactive_user, _ = _create_user_and_token(
        db_session, role_key="lab_supervisor", username="list_beta", facility_id=facility.id
    )
    inactive_user.is_active = False
    db_session.flush()

    empty_resp = users_client.get(
        "/api/v1/users",
        headers=admin_headers,
        params={"search": "definitely-no-matching-user-xyz"},
    )
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["items"] == []
    assert empty_body["total"] == 0
    assert empty_body["total_pages"] == 1
    assert empty_body["page"] == 1
    assert empty_body["limit"] == 20
    assert empty_body["counts"]["all"] >= 3
    assert empty_body["counts"]["inactive"] >= 1

    filtered_resp = users_client.get(
        "/api/v1/users",
        headers=admin_headers,
        params={
            "role": "lab_tech",
            "facility_id": str(facility.id),
            "is_active": "true",
            "search": "list_alpha",
            "sort_by": "username",
            "order": "asc",
            "page": 1,
            "limit": 1,
        },
    )
    assert filtered_resp.status_code == 200
    filtered_body = filtered_resp.json()
    assert filtered_body["total"] == 1
    assert filtered_body["limit"] == 1
    assert filtered_body["items"][0]["username"] == "list_alpha"
    assert filtered_body["counts"]["all"] >= 3

    bad_sort = users_client.get(
        "/api/v1/users",
        headers=admin_headers,
        params={"sort_by": "password_hash"},
    )
    assert bad_sort.status_code == 400


def test_patch_user_partial_update_deactivate_reset_totp_and_self_guard(
    users_client: TestClient,
    db_session: Session,
) -> None:
    facility = _create_facility(db_session, "04")
    admin_user, admin_headers = _create_user_and_token(
        db_session, role_key="admin", username="patch_admin"
    )
    target_user, target_headers = _create_user_and_token(
        db_session,
        role_key="lab_tech",
        username="patch_tech",
        facility_id=facility.id,
        totp_enabled=False,
    )
    target_user.totp_secret_encrypted = encrypt_secret("JBSWY3DPEHPK3PXP")
    target_user.totp_enabled = True
    db_session.flush()

    patch_name = users_client.patch(
        f"/api/v1/users/{target_user.id}",
        headers=admin_headers,
        json={"full_name": "Updated Tech Name"},
    )
    assert patch_name.status_code == 200
    assert patch_name.json()["full_name"] == "Updated Tech Name"
    assert patch_name.json()["role_key"] == "lab_tech"
    assert patch_name.json()["facility_id"] == str(facility.id)
    assert patch_name.json()["is_active"] is True

    reset_resp = users_client.patch(
        f"/api/v1/users/{target_user.id}",
        headers=admin_headers,
        json={"reset_totp": True},
    )
    assert reset_resp.status_code == 200
    assert reset_resp.json()["totp_enabled"] is False
    db_session.refresh(target_user)
    assert target_user.totp_secret_encrypted is None

    role_change = users_client.patch(
        f"/api/v1/users/{target_user.id}",
        headers=admin_headers,
        json={"role_key": "evaluator", "facility_id": None},
    )
    assert role_change.status_code == 200
    assert role_change.json()["role_key"] == "evaluator"
    assert role_change.json()["facility_id"] is None

    deactivate_resp = users_client.patch(
        f"/api/v1/users/{target_user.id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert deactivate_resp.status_code == 200
    assert deactivate_resp.json()["is_active"] is False
    assert users_client.get("/api/v1/auth/me", headers=target_headers).status_code == 403

    assert (
        users_client.patch(
            f"/api/v1/users/{admin_user.id}",
            headers=admin_headers,
            json={"is_active": False},
        ).status_code
        == 400
    )
    assert (
        users_client.patch(
            f"/api/v1/users/{admin_user.id}",
            headers=admin_headers,
            json={"role_key": "evaluator", "facility_id": None},
        ).status_code
        == 400
    )
    assert (
        users_client.patch(
            f"/api/v1/users/{uuid.uuid4()}",
            headers=admin_headers,
            json={"full_name": "Missing User"},
        ).status_code
        == 404
    )
    assert (
        users_client.patch(
            f"/api/v1/users/{target_user.id}",
            headers=admin_headers,
            json={"full_name": None},
        ).status_code
        == 422
    )
