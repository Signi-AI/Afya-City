import math
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.testclient import TestClient
from geoalchemy2 import Geometry
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import engine, get_db
from app.core.rbac import ensure_facility_access
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.auth import FacilityBackupApprover, Role, User
from app.models.facility import Facility
from app.models.governance import AuditLog
from app.services.audit import (
    AUDIT_ACTION_BACKUP_APPROVER_ASSIGNED,
    AUDIT_ACTION_BACKUP_APPROVER_REMOVED,
    AUDIT_ACTION_BACKUP_APPROVER_UPDATED,
    AUDIT_ACTION_FACILITY_CREATED,
    AUDIT_ACTION_FACILITY_UPDATED,
)
from scripts import seed_facilities as seed_facilities_script
from scripts.seed_facilities import seed_facilities
from scripts.seed_roles import seed_roles

TEST_SECRET_KEY = "synthetic-facilities-test-jwt-secret-key-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


@pytest.fixture(autouse=True)
def configure_facilities_test_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[None, None, None]:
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
def facilities_client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _create_user_and_headers(
    db: Session,
    *,
    role_key: str,
    username: str,
    facility_id: uuid.UUID | None = None,
    is_active: bool = True,
) -> tuple[User, dict[str, str]]:
    role = db.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        username=username,
        email=f"{username}@example.org",
        full_name=f"Synthetic {username}",
        password_hash=hash_password("SyntheticPassword123!"),
        role_id=role.id,
        facility_id=facility_id,
        totp_enabled=role.requires_totp,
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


def _create_facility(
    db: Session,
    *,
    code: str,
    name: str,
    facility_type: str = "health_centre",
    ward: str | None = "Forest",
    is_pilot: bool = False,
    is_active: bool = True,
    dhis2_org_unit_id: str | None = None,
) -> Facility:
    facility = Facility(
        code=code,
        name=name,
        facility_type=facility_type,
        ward=ward,
        is_pilot=is_pilot,
        is_active=is_active,
        dhis2_org_unit_id=dhis2_org_unit_id,
    )
    db.add(facility)
    db.flush()
    return facility


def test_seed_facilities_default_csv_idempotent_and_postgis_points(db_session: Session) -> None:
    first_summary = seed_facilities(db_session)
    assert first_summary["created"] + first_summary["updated"] + first_summary["unchanged"] == 19

    count_after_first = int(
        db_session.scalar(
            select(func.count(Facility.id)).where(Facility.code.like("SYN-MBY-%"))
        )
        or 0
    )
    assert count_after_first == 19

    second_summary = seed_facilities(db_session)
    assert second_summary == {"created": 0, "updated": 0, "unchanged": 19}

    count_after_second = int(
        db_session.scalar(
            select(func.count(Facility.id)).where(Facility.code.like("SYN-MBY-%"))
        )
        or 0
    )
    assert count_after_second == 19

    pilot_count = int(
        db_session.scalar(
            select(func.count(Facility.id)).where(
                Facility.code.like("SYN-MBY-%"),
                Facility.is_pilot.is_(True),
            )
        )
        or 0
    )
    assert pilot_count == 6

    row = db_session.execute(
        select(
            Facility,
            func.ST_SRID(cast(Facility.location, Geometry)),
            func.ST_GeometryType(cast(Facility.location, Geometry)),
            func.ST_Y(cast(Facility.location, Geometry)),
            func.ST_X(cast(Facility.location, Geometry)),
        ).where(Facility.code == "SYN-MBY-001")
    ).one()
    facility, srid, geom_type, lat, lng = row
    assert facility.name == "Mbeya Zonal Referral Hospital"
    assert facility.facility_type == "hospital"
    assert facility.dhis2_org_unit_id == "SYN_OU_001"
    assert srid == 4326
    assert geom_type == "ST_Point"
    assert math.isclose(lat, -8.9094, abs_tol=1e-6)
    assert math.isclose(lng, 33.4608, abs_tol=1e-6)

    dispensary = db_session.scalar(select(Facility).where(Facility.code == "SYN-MBY-019"))
    assert dispensary is not None
    assert dispensary.dhis2_org_unit_id is None
    assert dispensary.is_pilot is False


def test_seed_facilities_custom_csv_updates_preserves_active_and_rejects_invalid(
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    @contextmanager
    def fake_session_local() -> Generator[Session, None, None]:
        yield db_session

    monkeypatch.setattr("app.core.db.SessionLocal", fake_session_local)

    csv_path = tmp_path / "custom_facilities.csv"
    csv_path.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-CST-001,Custom Clinic One,health_centre,Forest,-8.9100,33.4600,true,SYN_CST_OU_1\n"
        "SYN-CST-002,Custom Dispensary Two,dispensary,, , ,false,\n",
        encoding="utf-8",
    )

    assert seed_facilities_script.main(["--csv", str(csv_path)]) == 0
    assert "created=2 updated=0 unchanged=0" in capsys.readouterr().out

    assert seed_facilities_script.main(["--csv", str(csv_path)]) == 0
    assert "created=0 updated=0 unchanged=2" in capsys.readouterr().out

    clinic = db_session.scalar(select(Facility).where(Facility.code == "SYN-CST-001"))
    assert clinic is not None
    clinic.is_active = False
    db_session.flush()

    csv_path.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-CST-001,Custom Clinic Renamed,hospital,Sisimba,-8.9200,33.4700,false,SYN_CST_OU_1\n"
        "SYN-CST-002,Custom Dispensary Two,dispensary,,, ,false,\n",
        encoding="utf-8",
    )
    assert seed_facilities_script.main(["--csv", str(csv_path)]) == 0
    assert "created=0 updated=1 unchanged=1" in capsys.readouterr().out

    updated_row = db_session.execute(
        select(
            Facility,
            func.ST_Y(cast(Facility.location, Geometry)),
            func.ST_X(cast(Facility.location, Geometry)),
        ).where(Facility.code == "SYN-CST-001")
    ).one()
    assert updated_row[0].name == "Custom Clinic Renamed"
    assert updated_row[0].facility_type == "hospital"
    assert updated_row[0].is_active is False
    assert math.isclose(updated_row[1], -8.9200, abs_tol=1e-6)
    assert math.isclose(updated_row[2], 33.4700, abs_tol=1e-6)

    swap_csv = tmp_path / "swap_dhis2.csv"
    swap_csv.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-SWP-001,Swap One,hospital,Forest,-8.91,33.46,true,SYN_SWP_OU_A\n"
        "SYN-SWP-002,Swap Two,dispensary,Sisimba,-8.92,33.47,false,SYN_SWP_OU_B\n",
        encoding="utf-8",
    )
    assert seed_facilities(db_session, swap_csv) == {"created": 2, "updated": 0, "unchanged": 0}

    swap_csv.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-SWP-001,Swap One,hospital,Forest,-8.91,33.46,true,SYN_SWP_OU_B\n"
        "SYN-SWP-002,Swap Two,dispensary,Sisimba,-8.92,33.47,false,SYN_SWP_OU_A\n",
        encoding="utf-8",
    )
    assert seed_facilities(db_session, swap_csv) == {"created": 0, "updated": 2, "unchanged": 0}
    swapped_one = db_session.scalar(select(Facility).where(Facility.code == "SYN-SWP-001"))
    swapped_two = db_session.scalar(select(Facility).where(Facility.code == "SYN-SWP-002"))
    assert swapped_one is not None and swapped_one.dhis2_org_unit_id == "SYN_SWP_OU_B"
    assert swapped_two is not None and swapped_two.dhis2_org_unit_id == "SYN_SWP_OU_A"

    swap_csv.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-SWP-001,Swap One,hospital,Forest,,,true,\n"
        "SYN-SWP-002,Swap Two,dispensary,Sisimba,-8.92,33.47,false,SYN_SWP_OU_B\n",
        encoding="utf-8",
    )
    assert seed_facilities(db_session, swap_csv) == {"created": 0, "updated": 2, "unchanged": 0}
    db_session.refresh(swapped_one)
    db_session.refresh(swapped_two)
    assert swapped_one.dhis2_org_unit_id is None
    assert swapped_one.location is None
    assert swapped_two.dhis2_org_unit_id == "SYN_SWP_OU_B"

    conflict_csv = tmp_path / "conflict_db_dhis2.csv"
    conflict_csv.write_text(
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
        "SYN-CNF-001,Conflict Facility,hospital,Forest,-8.91,33.46,false,SYN_SWP_OU_B\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="SYN-SWP-002"):
        seed_facilities(db_session, conflict_csv)

    missing_csv = tmp_path / "does_not_exist.csv"
    assert seed_facilities_script.main(["--csv", str(missing_csv)]) == 1

    invalid_csv_cases = [
        "code,name\nSYN-BAD-1,Missing Columns\n",
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id,name\n"
            "SYN-BAD-1,One,hospital,Forest,-8.9,33.4,true,,DuplicateHeader\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Extra Col,hospital,Forest,-8.9,33.4,true,SYN_X_1,UNEXPECTED\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Short Row,hospital,Forest,-8.9,33.4,true\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Bad Type,clinic,Forest,-8.9,33.4,true,\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Out Of Range,hospital,Forest,95.0,33.4,true,\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Unpaired Coord,hospital,Forest,-8.9,,true,\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-BAD-1,Bad Bool,hospital,Forest,-8.9,33.4,maybe,\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-DUP-1,One,hospital,Forest,-8.9,33.4,true,\n"
            "syn-dup-1,Two,hospital,Forest,-8.9,33.4,false,\n"
        ),
        (
            "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n"
            "SYN-DOU-1,One,hospital,Forest,-8.9,33.4,true,SYN_DUP_OU\n"
            "SYN-DOU-2,Two,hospital,Forest,-8.9,33.4,false,SYN_DUP_OU\n"
        ),
        "code,name,facility_type,ward,lat,lng,is_pilot,dhis2_org_unit_id\n",
    ]
    for index, csv_content in enumerate(invalid_csv_cases):
        bad_file = tmp_path / f"bad_{index}.csv"
        bad_file.write_text(csv_content, encoding="utf-8")
        assert seed_facilities_script.main(["--csv", str(bad_file)]) == 1


def test_list_facilities_pagination_filters_empty_200_and_scoping(
    facilities_client: TestClient,
    db_session: Session,
) -> None:
    seed_facilities(db_session)
    zonal = db_session.scalar(select(Facility).where(Facility.code == "SYN-MBY-001"))
    regional = db_session.scalar(select(Facility).where(Facility.code == "SYN-MBY-002"))
    igawilo = db_session.scalar(select(Facility).where(Facility.code == "SYN-MBY-003"))
    iyunga = db_session.scalar(select(Facility).where(Facility.code == "SYN-MBY-004"))
    assert (
        zonal is not None
        and regional is not None
        and igawilo is not None
        and iyunga is not None
    )

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="fac_list_admin"
    )
    _, cmoh_headers = _create_user_and_headers(
        db_session, role_key="cmoh", username="fac_list_cmoh"
    )
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="fac_list_tech", facility_id=zonal.id
    )
    supervisor, sup_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="fac_list_sup", facility_id=zonal.id
    )

    now = datetime.now(UTC)
    db_session.add_all(
        [
            FacilityBackupApprover(
                facility_id=regional.id,
                user_id=supervisor.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=7),
            ),
            FacilityBackupApprover(
                facility_id=igawilo.id,
                user_id=supervisor.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=10),
                ends_at=now - timedelta(days=2),
            ),
            FacilityBackupApprover(
                facility_id=iyunga.id,
                user_id=supervisor.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now + timedelta(days=2),
                ends_at=now + timedelta(days=10),
            ),
        ]
    )
    db_session.flush()

    assert facilities_client.get("/api/v1/facilities").status_code == 401

    empty_resp = facilities_client.get(
        "/api/v1/facilities",
        headers=admin_headers,
        params={"search": "definitely-no-facility-match-xyz"},
    )
    assert empty_resp.status_code == 200
    empty_body = empty_resp.json()
    assert empty_body["items"] == []
    assert empty_body["total"] == 0
    assert empty_body["total_pages"] == 1
    assert empty_body["page"] == 1
    assert empty_body["limit"] == 20
    assert empty_body["counts"]["all"] >= 19
    assert empty_body["counts"]["pilot"] >= 6
    assert empty_body["counts"]["hospital"] >= 2

    filtered_resp = facilities_client.get(
        "/api/v1/facilities",
        headers=cmoh_headers,
        params={
            "facility_type": "hospital",
            "is_pilot": "true",
            "is_active": "true",
            "search": "SYN-MBY-",
            "sort_by": "code",
            "order": "asc",
            "page": 1,
            "limit": 1,
        },
    )
    assert filtered_resp.status_code == 200
    filtered_body = filtered_resp.json()
    assert filtered_body["total"] == 2
    assert filtered_body["total_pages"] == 2
    assert filtered_body["limit"] == 1
    assert len(filtered_body["items"]) == 1
    first_item = filtered_body["items"][0]
    assert first_item["code"] == "SYN-MBY-001"
    assert math.isclose(first_item["lat"], -8.9094, abs_tol=1e-6)
    assert math.isclose(first_item["lng"], 33.4608, abs_tol=1e-6)

    page2_resp = facilities_client.get(
        "/api/v1/facilities",
        headers=cmoh_headers,
        params={
            "facility_type": "hospital",
            "is_pilot": "true",
            "search": "SYN-MBY-",
            "sort_by": "code",
            "order": "asc",
            "page": 2,
            "limit": 1,
        },
    )
    assert page2_resp.status_code == 200
    assert page2_resp.json()["items"][0]["code"] == "SYN-MBY-002"

    bad_sort = facilities_client.get(
        "/api/v1/facilities",
        headers=admin_headers,
        params={"sort_by": "location"},
    )
    assert bad_sort.status_code == 400

    bad_type = facilities_client.get(
        "/api/v1/facilities",
        headers=admin_headers,
        params={"facility_type": "clinic"},
    )
    assert bad_type.status_code == 422

    wildcard_search = facilities_client.get(
        "/api/v1/facilities",
        headers=admin_headers,
        params={"search": "%"},
    )
    assert wildcard_search.status_code == 200
    assert wildcard_search.json()["total"] == 0

    _, manager_headers = _create_user_and_headers(
        db_session, role_key="facility_manager", username="fac_list_mgr", facility_id=zonal.id
    )
    _, city_staff_headers = _create_user_and_headers(
        db_session, role_key="city_health_staff", username="fac_list_city"
    )
    _, clinician_headers = _create_user_and_headers(
        db_session, role_key="clinician", username="fac_list_clin"
    )
    _, evaluator_headers = _create_user_and_headers(
        db_session, role_key="evaluator", username="fac_list_eval"
    )

    tech_list = facilities_client.get("/api/v1/facilities", headers=tech_headers)
    assert tech_list.status_code == 200
    assert tech_list.json()["total"] == 1
    assert tech_list.json()["items"][0]["id"] == str(zonal.id)
    assert tech_list.json()["counts"]["all"] == 1

    mgr_list = facilities_client.get("/api/v1/facilities", headers=manager_headers)
    assert mgr_list.status_code == 200
    assert mgr_list.json()["total"] == 1
    assert mgr_list.json()["items"][0]["id"] == str(zonal.id)

    for city_headers in (city_staff_headers, clinician_headers, evaluator_headers):
        city_list = facilities_client.get("/api/v1/facilities", headers=city_headers)
        assert city_list.status_code == 200
        assert city_list.json()["counts"]["all"] >= 19

    sup_list = facilities_client.get(
        "/api/v1/facilities",
        headers=sup_headers,
        params={"sort_by": "code", "order": "asc"},
    )
    assert sup_list.status_code == 200
    assert sup_list.json()["total"] == 2
    assert [item["code"] for item in sup_list.json()["items"]] == ["SYN-MBY-001", "SYN-MBY-002"]
    assert (
        facilities_client.get(f"/api/v1/facilities/{igawilo.id}", headers=sup_headers).status_code
        == 403
    )
    assert (
        facilities_client.get(f"/api/v1/facilities/{iyunga.id}", headers=sup_headers).status_code
        == 403
    )


def test_get_facility_detail_access_and_backup_approvers_visibility(
    facilities_client: TestClient,
    db_session: Session,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-DET-A", name="Detail Facility A")
    facility_b = _create_facility(db_session, code="SYN-DET-B", name="Detail Facility B")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="det_admin"
    )
    _, cmoh_headers = _create_user_and_headers(db_session, role_key="cmoh", username="det_cmoh")
    _, eval_headers = _create_user_and_headers(
        db_session, role_key="evaluator", username="det_eval"
    )
    _, clinician_headers = _create_user_and_headers(
        db_session, role_key="clinician", username="det_clin"
    )
    _, tech_a_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="det_tech_a", facility_id=facility_a.id
    )
    _, manager_b_headers = _create_user_and_headers(
        db_session, role_key="facility_manager", username="det_mgr_b", facility_id=facility_b.id
    )
    sup_a, sup_a_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_a", facility_id=facility_a.id
    )
    sup_inactive_backup, _ = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_other", facility_id=facility_a.id
    )
    sup_expired, _ = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_expired", facility_id=facility_a.id
    )
    sup_future, _ = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_future", facility_id=facility_a.id
    )
    sup_deactivated_user, _ = _create_user_and_headers(
        db_session,
        role_key="lab_supervisor",
        username="det_sup_disabled",
        facility_id=facility_a.id,
        is_active=False,
    )
    demoted_tech, _ = _create_user_and_headers(
        db_session, role_key="lab_tech", username="det_demoted_tech", facility_id=facility_a.id
    )

    now = datetime.now(UTC)
    db_session.add_all(
        [
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_a.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=5),
            ),
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_inactive_backup.id,
                assigned_by_user_id=admin.id,
                is_active=False,
            ),
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_expired.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=10),
                ends_at=now - timedelta(days=1),
            ),
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_future.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now + timedelta(days=1),
                ends_at=now + timedelta(days=10),
            ),
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_deactivated_user.id,
                assigned_by_user_id=admin.id,
                is_active=True,
            ),
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=demoted_tech.id,
                assigned_by_user_id=admin.id,
                is_active=True,
            ),
        ]
    )
    db_session.flush()

    assert (
        facilities_client.get(
            f"/api/v1/facilities/{uuid.uuid4()}", headers=admin_headers
        ).status_code
        == 404
    )
    assert (
        facilities_client.get(
            f"/api/v1/facilities/{facility_b.id}", headers=tech_a_headers
        ).status_code
        == 403
    )
    assert (
        facilities_client.get(
            f"/api/v1/facilities/{facility_a.id}", headers=manager_b_headers
        ).status_code
        == 403
    )

    admin_detail = facilities_client.get(
        f"/api/v1/facilities/{facility_b.id}", headers=admin_headers
    )
    assert admin_detail.status_code == 200
    assert len(admin_detail.json()["backup_approvers"]) == 6

    for headers in (cmoh_headers, eval_headers, sup_a_headers, manager_b_headers):
        resp = facilities_client.get(f"/api/v1/facilities/{facility_b.id}", headers=headers)
        assert resp.status_code == 200
        approvers = resp.json()["backup_approvers"]
        assert len(approvers) == 1
        assert approvers[0]["user_id"] == str(sup_a.id)
        assert approvers[0]["user_username"] == "det_sup_a"

    clinician_detail = facilities_client.get(
        f"/api/v1/facilities/{facility_b.id}", headers=clinician_headers
    )
    assert clinician_detail.status_code == 200
    assert clinician_detail.json()["backup_approvers"] == []

    tech_own_detail = facilities_client.get(
        f"/api/v1/facilities/{facility_a.id}", headers=tech_a_headers
    )
    assert tech_own_detail.status_code == 200
    assert tech_own_detail.json()["backup_approvers"] == []


def test_admin_create_and_update_facility_postgis_conflicts_rbac_and_audit(
    facilities_client: TestClient,
    db_session: Session,
) -> None:
    base_facility = _create_facility(db_session, code="SYN-CRUD-BASE", name="Base Facility")
    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="fac_crud_admin"
    )

    for role_key in (
        "lab_tech",
        "lab_supervisor",
        "facility_manager",
        "cmoh",
        "city_health_staff",
        "clinician",
        "evaluator",
    ):
        scoped_facility_id = (
            base_facility.id
            if role_key in {"lab_tech", "lab_supervisor", "facility_manager"}
            else None
        )
        _, headers = _create_user_and_headers(
            db_session,
            role_key=role_key,
            username=f"fac_no_write_{role_key}",
            facility_id=scoped_facility_id,
        )
        assert (
            facilities_client.post(
                "/api/v1/facilities",
                headers=headers,
                json={
                    "code": f"SYN-BLK-{role_key}",
                    "name": "Blocked Create",
                    "facility_type": "dispensary",
                },
            ).status_code
            == 403
        )
        assert (
            facilities_client.patch(
                f"/api/v1/facilities/{base_facility.id}",
                headers=headers,
                json={"name": "Blocked Update"},
            ).status_code
            == 403
        )

    create_resp = facilities_client.post(
        "/api/v1/facilities",
        headers=admin_headers,
        json={
            "code": "SYN-NEW-001",
            "name": "Synthetic New Hospital",
            "facility_type": "hospital",
            "ward": "Mwakibete",
            "dhis2_org_unit_id": "SYN_NEW_OU_001",
            "lat": -8.9123,
            "lng": 33.4567,
            "is_pilot": True,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    created_id = created["id"]
    assert created["code"] == "SYN-NEW-001"
    assert created["ward"] == "Mwakibete"
    assert created["dhis2_org_unit_id"] == "SYN_NEW_OU_001"
    assert math.isclose(created["lat"], -8.9123, abs_tol=1e-6)
    assert math.isclose(created["lng"], 33.4567, abs_tol=1e-6)
    assert created["is_pilot"] is True
    assert created["is_active"] is True

    stored_coords = db_session.execute(
        select(
            func.ST_SRID(cast(Facility.location, Geometry)),
            func.ST_Y(cast(Facility.location, Geometry)),
            func.ST_X(cast(Facility.location, Geometry)),
        ).where(Facility.id == uuid.UUID(created_id))
    ).one()
    assert stored_coords[0] == 4326
    assert math.isclose(stored_coords[1], -8.9123, abs_tol=1e-6)
    assert math.isclose(stored_coords[2], 33.4567, abs_tol=1e-6)

    dup_code_resp = facilities_client.post(
        "/api/v1/facilities",
        headers=admin_headers,
        json={
            "code": "syn-new-001",
            "name": "Duplicate Code Facility",
            "facility_type": "dispensary",
        },
    )
    assert dup_code_resp.status_code == 409

    dup_dhis2_resp = facilities_client.post(
        "/api/v1/facilities",
        headers=admin_headers,
        json={
            "code": "SYN-NEW-002",
            "name": "Duplicate DHIS2 Facility",
            "facility_type": "dispensary",
            "dhis2_org_unit_id": "SYN_NEW_OU_001",
        },
    )
    assert dup_dhis2_resp.status_code == 409

    assert (
        facilities_client.post(
            "/api/v1/facilities",
            headers=admin_headers,
            json={
                "code": "SYN-BAD-COORD",
                "name": "Missing Lng",
                "facility_type": "dispensary",
                "lat": -8.9,
            },
        ).status_code
        == 422
    )
    assert (
        facilities_client.post(
            "/api/v1/facilities",
            headers=admin_headers,
            json={
                "code": "SYN-BOOL-COORD",
                "name": "Boolean Coords",
                "facility_type": "dispensary",
                "lat": True,
                "lng": False,
            },
        ).status_code
        == 422
    )
    assert (
        facilities_client.post(
            "/api/v1/facilities",
            headers=admin_headers,
            json={
                "code": "SYN BAD SPACE",
                "name": "Bad Code",
                "facility_type": "dispensary",
            },
        ).status_code
        == 422
    )

    partial_patch = facilities_client.patch(
        f"/api/v1/facilities/{created_id}",
        headers=admin_headers,
        json={"name": "Synthetic Renamed Hospital", "is_pilot": False},
    )
    assert partial_patch.status_code == 200
    patched = partial_patch.json()
    assert patched["name"] == "Synthetic Renamed Hospital"
    assert patched["is_pilot"] is False
    assert patched["code"] == "SYN-NEW-001"
    assert patched["ward"] == "Mwakibete"
    assert math.isclose(patched["lat"], -8.9123, abs_tol=1e-6)
    assert math.isclose(patched["lng"], 33.4567, abs_tol=1e-6)

    clear_coords = facilities_client.patch(
        f"/api/v1/facilities/{created_id}",
        headers=admin_headers,
        json={"lat": None, "lng": None, "ward": ""},
    )
    assert clear_coords.status_code == 200
    assert clear_coords.json()["lat"] is None
    assert clear_coords.json()["lng"] is None
    assert clear_coords.json()["ward"] is None

    set_coords = facilities_client.patch(
        f"/api/v1/facilities/{created_id}",
        headers=admin_headers,
        json={"lat": -8.95, "lng": 33.49},
    )
    assert set_coords.status_code == 200
    assert math.isclose(set_coords.json()["lat"], -8.95, abs_tol=1e-6)
    assert math.isclose(set_coords.json()["lng"], 33.49, abs_tol=1e-6)

    noop_patch = facilities_client.patch(
        f"/api/v1/facilities/{created_id}",
        headers=admin_headers,
        json={},
    )
    assert noop_patch.status_code == 200
    assert noop_patch.json()["name"] == "Synthetic Renamed Hospital"

    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{created_id}",
            headers=admin_headers,
            json={"lat": -8.91},
        ).status_code
        == 422
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{created_id}",
            headers=admin_headers,
            json={"lat": True, "lng": False},
        ).status_code
        == 422
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{created_id}",
            headers=admin_headers,
            json={"name": None},
        ).status_code
        == 422
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{created_id}",
            headers=admin_headers,
            json={"code": "SYN-CRUD-BASE"},
        ).status_code
        == 409
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{uuid.uuid4()}",
            headers=admin_headers,
            json={"name": "Missing Facility"},
        ).status_code
        == 404
    )

    audit_entries = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == created_id)
    ).all()
    actions = {entry.action for entry in audit_entries}
    assert AUDIT_ACTION_FACILITY_CREATED in actions
    assert AUDIT_ACTION_FACILITY_UPDATED in actions
    assert all(entry.actor_user_id == admin.id for entry in audit_entries)
    created_log = next(
        entry for entry in audit_entries if entry.action == AUDIT_ACTION_FACILITY_CREATED
    )
    assert created_log.metadata_json is not None
    assert created_log.metadata_json["facility_code"] == "SYN-NEW-001"


def test_backup_approver_crud_validation_rbac_audit_and_access_gate(
    facilities_client: TestClient,
    db_session: Session,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-BK-A", name="Backup Primary A")
    facility_b = _create_facility(db_session, code="SYN-BK-B", name="Backup Target B")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="bk_admin"
    )
    supervisor, sup_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="bk_sup_a", facility_id=facility_a.id
    )
    inactive_sup, _ = _create_user_and_headers(
        db_session,
        role_key="lab_supervisor",
        username="bk_sup_inactive",
        facility_id=facility_a.id,
        is_active=False,
    )
    lab_tech, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="bk_tech_a", facility_id=facility_a.id
    )
    _, eval_headers = _create_user_and_headers(
        db_session, role_key="evaluator", username="bk_eval"
    )
    _, cmoh_headers = _create_user_and_headers(db_session, role_key="cmoh", username="bk_cmoh")

    for forbidden_headers in (sup_headers, tech_headers, eval_headers, cmoh_headers):
        assert (
            facilities_client.post(
                f"/api/v1/facilities/{facility_b.id}/backup-approvers",
                headers=forbidden_headers,
                json={"user_id": str(supervisor.id)},
            ).status_code
            == 403
        )

    now = datetime.now(UTC)
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{uuid.uuid4()}/backup-approvers",
            headers=admin_headers,
            json={"user_id": str(supervisor.id)},
        ).status_code
        == 404
    )
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers",
            headers=admin_headers,
            json={"user_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers",
            headers=admin_headers,
            json={"user_id": str(lab_tech.id)},
        ).status_code
        == 400
    )
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers",
            headers=admin_headers,
            json={"user_id": str(inactive_sup.id)},
        ).status_code
        == 400
    )
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{facility_a.id}/backup-approvers",
            headers=admin_headers,
            json={"user_id": str(supervisor.id)},
        ).status_code
        == 400
    )
    assert (
        facilities_client.post(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers",
            headers=admin_headers,
            json={
                "user_id": str(supervisor.id),
                "starts_at": (now + timedelta(days=5)).isoformat(),
                "ends_at": (now + timedelta(days=1)).isoformat(),
            },
        ).status_code
        == 422
    )

    with pytest.raises(HTTPException) as exc_before:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_before.value.status_code == 403

    starts_at = now - timedelta(hours=1)
    ends_at = now + timedelta(days=7)
    create_resp = facilities_client.post(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers",
        headers=admin_headers,
        json={
            "user_id": str(supervisor.id),
            "is_active": True,
            "starts_at": starts_at.isoformat(),
            "ends_at": ends_at.isoformat(),
        },
    )
    assert create_resp.status_code == 201
    assignment = create_resp.json()
    assignment_id = assignment["id"]
    assert assignment["facility_id"] == str(facility_b.id)
    assert assignment["user_id"] == str(supervisor.id)
    assert assignment["user_username"] == "bk_sup_a"
    assert assignment["assigned_by_user_id"] == str(admin.id)
    assert assignment["is_active"] is True

    dup_resp = facilities_client.post(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers",
        headers=admin_headers,
        json={"user_id": str(supervisor.id)},
    )
    assert dup_resp.status_code == 409

    ensure_facility_access(
        supervisor, facility_b.id, db=db_session, allow_backup_approver=True
    )
    with pytest.raises(HTTPException) as exc_disallowed:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=False
        )
    assert exc_disallowed.value.status_code == 403

    for forbidden_headers in (sup_headers, tech_headers, eval_headers, cmoh_headers):
        assert (
            facilities_client.patch(
                f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
                headers=forbidden_headers,
                json={"is_active": False},
            ).status_code
            == 403
        )
        assert (
            facilities_client.delete(
                f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
                headers=forbidden_headers,
            ).status_code
            == 403
        )

    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_a.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"is_active": False},
        ).status_code
        == 404
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"is_active": None},
        ).status_code
        == 422
    )
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"ends_at": (starts_at - timedelta(hours=2)).isoformat()},
        ).status_code
        == 400
    )

    deactivate_resp = facilities_client.patch(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert deactivate_resp.status_code == 200
    assert deactivate_resp.json()["is_active"] is False
    assert deactivate_resp.json()["starts_at"] is not None
    assert deactivate_resp.json()["ends_at"] is not None

    with pytest.raises(HTTPException) as exc_inactive:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_inactive.value.status_code == 403

    supervisor.is_active = False
    db_session.flush()
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"is_active": True},
        ).status_code
        == 400
    )
    supervisor.is_active = True
    db_session.flush()

    reactivate_resp = facilities_client.patch(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
        headers=admin_headers,
        json={"is_active": True, "ends_at": None},
    )
    assert reactivate_resp.status_code == 200
    assert reactivate_resp.json()["is_active"] is True
    assert reactivate_resp.json()["ends_at"] is None

    ensure_facility_access(
        supervisor, facility_b.id, db=db_session, allow_backup_approver=True
    )

    lab_tech_role = db_session.scalar(select(Role).where(Role.key == "lab_tech"))
    supervisor_role = db_session.scalar(select(Role).where(Role.key == "lab_supervisor"))
    assert lab_tech_role is not None and supervisor_role is not None
    supervisor.role_id = lab_tech_role.id
    supervisor.role = lab_tech_role
    db_session.flush()
    with pytest.raises(HTTPException) as exc_demoted:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_demoted.value.status_code == 403
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"ends_at": (now + timedelta(days=30)).isoformat()},
        ).status_code
        == 400
    )
    deactivate_demoted = facilities_client.patch(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert deactivate_demoted.status_code == 200
    assert deactivate_demoted.json()["is_active"] is False
    supervisor.role_id = supervisor_role.id
    supervisor.role = supervisor_role
    db_session.flush()

    reactivate_again = facilities_client.patch(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
        headers=admin_headers,
        json={"is_active": True},
    )
    assert reactivate_again.status_code == 200
    supervisor.is_active = False
    db_session.flush()
    with pytest.raises(HTTPException) as exc_inactive_user:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_inactive_user.value.status_code == 403
    assert (
        facilities_client.patch(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
            json={"ends_at": (now + timedelta(days=14)).isoformat()},
        ).status_code
        == 400
    )
    supervisor.is_active = True
    db_session.flush()

    delete_resp = facilities_client.delete(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
        headers=admin_headers,
    )
    assert delete_resp.status_code == 204
    assert delete_resp.content == b""

    assert (
        facilities_client.delete(
            f"/api/v1/facilities/{facility_b.id}/backup-approvers/{assignment_id}",
            headers=admin_headers,
        ).status_code
        == 404
    )

    with pytest.raises(HTTPException) as exc_deleted:
        ensure_facility_access(
            supervisor, facility_b.id, db=db_session, allow_backup_approver=True
        )
    assert exc_deleted.value.status_code == 403

    audit_entries = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == assignment_id)
    ).all()
    actions = {entry.action for entry in audit_entries}
    assert actions == {
        AUDIT_ACTION_BACKUP_APPROVER_ASSIGNED,
        AUDIT_ACTION_BACKUP_APPROVER_UPDATED,
        AUDIT_ACTION_BACKUP_APPROVER_REMOVED,
    }
    assert all(entry.actor_user_id == admin.id for entry in audit_entries)
    assert all(entry.facility_id == facility_b.id for entry in audit_entries)


def test_integrity_error_race_fallback_returns_409(
    facilities_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-RACE-A", name="Race Facility A")
    facility_b = _create_facility(db_session, code="SYN-RACE-B", name="Race Facility B")
    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="race_admin"
    )
    supervisor, _ = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="race_sup", facility_id=facility_a.id
    )
    db_session.add(
        FacilityBackupApprover(
            facility_id=facility_b.id,
            user_id=supervisor.id,
            assigned_by_user_id=admin.id,
            is_active=True,
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.services.facilities._check_facility_uniqueness",
        lambda *args, **kwargs: None,
    )
    race_create_resp = facilities_client.post(
        "/api/v1/facilities",
        headers=admin_headers,
        json={
            "code": "SYN-RACE-A",
            "name": "Concurrent Duplicate Code",
            "facility_type": "dispensary",
        },
    )
    assert race_create_resp.status_code == 409

    race_update_resp = facilities_client.patch(
        f"/api/v1/facilities/{facility_b.id}",
        headers=admin_headers,
        json={"code": "SYN-RACE-A"},
    )
    assert race_update_resp.status_code == 409

    real_scalar = db_session.scalar
    skip_duplicate_check = {"remaining": 1}

    def scalar_skipping_backup_precheck(
        statement: object,
        *args: object,
        **kwargs: object,
    ) -> object:
        if (
            skip_duplicate_check["remaining"] > 0
            and "facility_backup_approvers" in str(statement)
        ):
            skip_duplicate_check["remaining"] -= 1
            return None
        return real_scalar(statement, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(db_session, "scalar", scalar_skipping_backup_precheck)
    race_backup_resp = facilities_client.post(
        f"/api/v1/facilities/{facility_b.id}/backup-approvers",
        headers=admin_headers,
        json={"user_id": str(supervisor.id)},
    )
    assert race_backup_resp.status_code == 409


