import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import engine, get_db
from app.core.rbac import RoleChecker, ensure_facility_access
from app.core.security import create_access_token, hash_password
from app.models.auth import FacilityBackupApprover, Role, User
from app.models.facility import Facility
from app.schemas.pagination import PaginationParams, compute_total_pages
from scripts.seed_roles import seed_roles

TEST_SECRET_KEY = "synthetic-rbac-test-jwt-secret-key-at-least-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


@pytest.fixture(autouse=True)
def configure_rbac_test_settings(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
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


def _create_facility(db: Session, code_suffix: str) -> Facility:
    facility = Facility(
        code=f"SYN-RBAC-{code_suffix}",
        name=f"Synthetic Facility {code_suffix}",
        facility_type="health_centre",
        ward="Forest",
        is_pilot=True,
        is_active=True,
    )
    db.add(facility)
    db.flush()
    return facility


def _create_user_with_role(
    db: Session,
    *,
    role_key: str,
    username: str,
    facility_id: uuid.UUID | None = None,
    totp_enabled: bool = True,
) -> User:
    role = db.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        username=username,
        email=f"{username}@example.org",
        full_name=f"Test {role_key}",
        password_hash=hash_password("SyntheticPassword123!"),
        role_id=role.id,
        facility_id=facility_id,
        totp_enabled=totp_enabled if role.requires_totp else False,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _build_rbac_test_client(db: Session) -> TestClient:
    mini_app = FastAPI()

    def override_get_db() -> Generator[Session, None, None]:
        yield db

    mini_app.dependency_overrides[get_db] = override_get_db

    @mini_app.get("/supervisor-only")
    def supervisor_only(
        user: Annotated[User, Depends(RoleChecker(["lab_supervisor"]))],
    ) -> dict[str, str]:
        return {"role": user.role.key}

    @mini_app.get("/review-readers")
    def review_readers(
        user: Annotated[User, Depends(RoleChecker(["lab_supervisor", "evaluator"]))],
    ) -> dict[str, str]:
        return {"role": user.role.key}

    return TestClient(mini_app)


def test_role_checker_rejects_empty_allowlist() -> None:
    with pytest.raises(ValueError):
        RoleChecker([])
    with pytest.raises(ValueError):
        RoleChecker(["   "])


def test_role_checker_has_no_implicit_admin_bypass(db_session: Session) -> None:
    client = _build_rbac_test_client(db_session)
    facility = _create_facility(db_session, "A")
    admin = _create_user_with_role(db_session, role_key="admin", username="rbac_admin")
    supervisor = _create_user_with_role(
        db_session,
        role_key="lab_supervisor",
        username="rbac_sup",
        facility_id=facility.id,
    )
    evaluator = _create_user_with_role(db_session, role_key="evaluator", username="rbac_eval")

    admin_token, _ = create_access_token(user_id=admin.id, role_key="admin")
    sup_token, _ = create_access_token(
        user_id=supervisor.id,
        role_key="lab_supervisor",
        facility_id=facility.id,
    )
    eval_token, _ = create_access_token(user_id=evaluator.id, role_key="evaluator")

    assert (
        client.get("/supervisor-only", headers={"Authorization": f"Bearer {admin_token}"})
        .status_code
        == 403
    )
    assert (
        client.get("/supervisor-only", headers={"Authorization": f"Bearer {eval_token}"})
        .status_code
        == 403
    )
    ok_resp = client.get("/supervisor-only", headers={"Authorization": f"Bearer {sup_token}"})
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"role": "lab_supervisor"}

    assert (
        client.get("/review-readers", headers={"Authorization": f"Bearer {eval_token}"})
        .status_code
        == 200
    )
    assert (
        client.get("/review-readers", headers={"Authorization": f"Bearer {admin_token}"})
        .status_code
        == 403
    )


def test_ensure_facility_access_scoping_and_backup_approver(db_session: Session) -> None:
    facility_a = _create_facility(db_session, "FA")
    facility_b = _create_facility(db_session, "FB")

    lab_tech = _create_user_with_role(
        db_session, role_key="lab_tech", username="fa_tech", facility_id=facility_a.id
    )
    supervisor = _create_user_with_role(
        db_session, role_key="lab_supervisor", username="fa_sup", facility_id=facility_a.id
    )
    cmoh = _create_user_with_role(db_session, role_key="cmoh", username="city_cmoh")
    admin = _create_user_with_role(db_session, role_key="admin", username="city_admin")
    evaluator = _create_user_with_role(db_session, role_key="evaluator", username="city_eval")

    ensure_facility_access(lab_tech, facility_a.id)
    with pytest.raises(HTTPException) as exc_info:
        ensure_facility_access(lab_tech, facility_b.id)
    assert exc_info.value.status_code == 403

    for city_user in (cmoh, admin, evaluator):
        ensure_facility_access(city_user, facility_a.id)
        ensure_facility_access(city_user, facility_b.id)

    now = datetime.now(UTC)
    expired_assignment = FacilityBackupApprover(
        facility_id=facility_b.id,
        user_id=supervisor.id,
        assigned_by_user_id=admin.id,
        is_active=True,
        starts_at=now - timedelta(days=10),
        ends_at=now - timedelta(days=1),
    )
    db_session.add(expired_assignment)
    db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_info.value.status_code == 403

    expired_assignment.is_active = False
    expired_assignment.ends_at = now + timedelta(days=5)
    db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_info.value.status_code == 403

    expired_assignment.is_active = True
    db_session.flush()

    with pytest.raises(HTTPException) as exc_info:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=False
        )
    assert exc_info.value.status_code == 403

    ensure_facility_access(
        supervisor, facility_b.id, db=db_session, allow_backup_approver=True
    )


def test_pagination_params_and_total_pages_edge_cases() -> None:
    params = PaginationParams(page=2, limit=25, search="  mbeya  ", sort_by="username", order="asc")
    assert params.offset == 25
    assert params.search == "mbeya"
    assert params.order == "asc"

    empty_search = PaginationParams(search="   ")
    assert empty_search.search is None

    with pytest.raises(ValueError):
        PaginationParams(page=0)
    with pytest.raises(ValueError):
        PaginationParams(limit=101)

    assert compute_total_pages(0, 20) == 1
    assert compute_total_pages(1, 20) == 1
    assert compute_total_pages(21, 20) == 2
    assert compute_total_pages(20, 0) == 1
