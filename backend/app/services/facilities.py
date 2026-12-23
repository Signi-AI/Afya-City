import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from geoalchemy2 import Geometry, WKTElement
from sqlalchemy import Select, and_, cast, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.rbac import ensure_facility_access
from app.models.auth import FacilityBackupApprover, Role, User
from app.models.facility import Facility
from app.schemas.facilities import (
    BackupApproverCreate,
    BackupApproverResponse,
    BackupApproverUpdate,
    FacilityCreate,
    FacilityDetailResponse,
    FacilityResponse,
    FacilityType,
    FacilityUpdate,
)
from app.schemas.pagination import PaginatedResponse, PaginationParams, compute_total_pages
from app.services.audit import (
    AUDIT_ACTION_BACKUP_APPROVER_ASSIGNED,
    AUDIT_ACTION_BACKUP_APPROVER_REMOVED,
    AUDIT_ACTION_BACKUP_APPROVER_UPDATED,
    AUDIT_ACTION_FACILITY_CREATED,
    AUDIT_ACTION_FACILITY_UPDATED,
    record_audit_event,
)

FACILITY_SORT_COLUMNS = {
    "created_at": Facility.created_at,
    "name": Facility.name,
    "code": Facility.code,
    "facility_type": Facility.facility_type,
    "ward": Facility.ward,
    "is_pilot": Facility.is_pilot,
    "is_active": Facility.is_active,
}

BACKUP_APPROVER_VIEWER_ROLES = frozenset(
    {"admin", "lab_supervisor", "facility_manager", "cmoh", "evaluator"}
)

LAT_EXPR = func.ST_Y(cast(Facility.location, Geometry)).label("lat")
LNG_EXPR = func.ST_X(cast(Facility.location, Geometry)).label("lng")


def build_point_wkt(lat: float, lng: float) -> WKTElement:
    return WKTElement(f"POINT({lng} {lat})", srid=4326)


def _escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def build_facility_response(
    facility: Facility,
    lat: float | None,
    lng: float | None,
) -> FacilityResponse:
    return FacilityResponse(
        id=facility.id,
        code=facility.code,
        name=facility.name,
        facility_type=facility.facility_type,  # type: ignore[arg-type]
        ward=facility.ward,
        dhis2_org_unit_id=facility.dhis2_org_unit_id,
        lat=float(lat) if lat is not None else None,
        lng=float(lng) if lng is not None else None,
        is_pilot=facility.is_pilot,
        is_active=facility.is_active,
        created_at=facility.created_at,
        updated_at=facility.updated_at,
    )


def build_backup_approver_response(
    assignment: FacilityBackupApprover,
) -> BackupApproverResponse:
    return BackupApproverResponse(
        id=assignment.id,
        facility_id=assignment.facility_id,
        user_id=assignment.user_id,
        user_username=assignment.user.username,
        user_full_name=assignment.user.full_name,
        user_email=assignment.user.email,
        assigned_by_user_id=assignment.assigned_by_user_id,
        is_active=assignment.is_active,
        starts_at=assignment.starts_at,
        ends_at=assignment.ends_at,
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
    )


def _fetch_facility_with_coords(
    db: Session,
    facility_id: uuid.UUID,
) -> tuple[Facility, float | None, float | None] | None:
    row = db.execute(
        select(Facility, LAT_EXPR, LNG_EXPR).where(Facility.id == facility_id)
    ).one_or_none()
    if row is None:
        return None
    return row[0], row[1], row[2]


def _active_backup_approver_clauses(now: datetime) -> tuple[Any, ...]:
    return (
        FacilityBackupApprover.is_active.is_(True),
        or_(
            FacilityBackupApprover.starts_at.is_(None),
            FacilityBackupApprover.starts_at <= now,
        ),
        or_(
            FacilityBackupApprover.ends_at.is_(None),
            FacilityBackupApprover.ends_at >= now,
        ),
    )


def _apply_facility_scope(
    stmt: Select[tuple[Facility]],
    current_user: User,
) -> Select[tuple[Facility]]:
    if not current_user.role.is_facility_scoped:
        return stmt

    if current_user.role.key == "lab_supervisor":
        now = datetime.now(UTC)
        active_backup_filter = Facility.backup_approvers.any(
            and_(
                FacilityBackupApprover.user_id == current_user.id,
                *_active_backup_approver_clauses(now),
            )
        )
        if current_user.facility_id is not None:
            return stmt.where(
                or_(Facility.id == current_user.facility_id, active_backup_filter)
            )
        return stmt.where(active_backup_filter)

    if current_user.facility_id is not None:
        return stmt.where(Facility.id == current_user.facility_id)
    return stmt.where(false())


def _compute_facility_counts(
    db: Session,
    scoped_stmt: Select[tuple[Facility]],
) -> dict[str, int]:
    scoped = scoped_stmt.subquery()
    row = db.execute(
        select(
            func.count(scoped.c.id),
            func.count(scoped.c.id).filter(scoped.c.is_pilot.is_(True)),
            func.count(scoped.c.id).filter(scoped.c.is_active.is_(True)),
            func.count(scoped.c.id).filter(scoped.c.facility_type == "hospital"),
            func.count(scoped.c.id).filter(scoped.c.facility_type == "health_centre"),
            func.count(scoped.c.id).filter(scoped.c.facility_type == "dispensary"),
        )
    ).one()
    total_count = int(row[0] or 0)
    pilot_count = int(row[1] or 0)
    active_count = int(row[2] or 0)
    return {
        "all": total_count,
        "pilot": pilot_count,
        "non_pilot": total_count - pilot_count,
        "active": active_count,
        "inactive": total_count - active_count,
        "hospital": int(row[3] or 0),
        "health_centre": int(row[4] or 0),
        "dispensary": int(row[5] or 0),
    }


def list_facilities(
    db: Session,
    pagination: PaginationParams,
    *,
    current_user: User,
    facility_type: FacilityType | None = None,
    is_pilot: bool | None = None,
    is_active: bool | None = None,
) -> PaginatedResponse[FacilityResponse]:
    sort_column = FACILITY_SORT_COLUMNS.get(pagination.sort_by)
    if sort_column is None:
        allowed = ", ".join(sorted(FACILITY_SORT_COLUMNS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by '{pagination.sort_by}'. Allowed values: {allowed}.",
        )

    scoped_stmt = _apply_facility_scope(select(Facility), current_user)
    counts = _compute_facility_counts(db, scoped_stmt)

    filtered_stmt = scoped_stmt
    if facility_type is not None:
        filtered_stmt = filtered_stmt.where(Facility.facility_type == facility_type)
    if is_pilot is not None:
        filtered_stmt = filtered_stmt.where(Facility.is_pilot.is_(is_pilot))
    if is_active is not None:
        filtered_stmt = filtered_stmt.where(Facility.is_active.is_(is_active))
    if pagination.search:
        escaped_pattern = f"%{_escape_like_pattern(pagination.search)}%"
        filtered_stmt = filtered_stmt.where(
            or_(
                Facility.code.ilike(escaped_pattern, escape="\\"),
                Facility.name.ilike(escaped_pattern, escape="\\"),
                Facility.ward.ilike(escaped_pattern, escape="\\"),
                Facility.dhis2_org_unit_id.ilike(escaped_pattern, escape="\\"),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(filtered_stmt.subquery())) or 0)

    if pagination.order == "asc":
        order_clauses = (sort_column.asc(), Facility.id.asc())
    else:
        order_clauses = (sort_column.desc(), Facility.id.desc())

    rows = db.execute(
        filtered_stmt.add_columns(LAT_EXPR, LNG_EXPR)
        .order_by(*order_clauses)
        .offset(pagination.offset)
        .limit(pagination.limit)
    ).all()

    return PaginatedResponse[FacilityResponse](
        items=[build_facility_response(row[0], row[1], row[2]) for row in rows],
        total=total,
        total_pages=compute_total_pages(total, pagination.limit),
        page=pagination.page,
        limit=pagination.limit,
        counts=counts,
    )


def get_facility_detail(
    db: Session,
    facility_id: uuid.UUID,
    *,
    current_user: User,
) -> FacilityDetailResponse:
    ensure_facility_access(
        current_user,
        facility_id,
        db=db,
        allow_backup_approver=(current_user.role.key == "lab_supervisor"),
    )

    loaded = _fetch_facility_with_coords(db, facility_id)
    if loaded is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facility not found.",
        )

    facility, lat, lng = loaded
    backup_approvers: list[BackupApproverResponse] = []
    if current_user.role.key in BACKUP_APPROVER_VIEWER_ROLES:
        approvers_stmt = (
            select(FacilityBackupApprover)
            .options(joinedload(FacilityBackupApprover.user))
            .where(FacilityBackupApprover.facility_id == facility.id)
        )
        if current_user.role.key != "admin":
            now = datetime.now(UTC)
            approvers_stmt = approvers_stmt.where(
                *_active_backup_approver_clauses(now),
                FacilityBackupApprover.user.has(
                    and_(
                        User.is_active.is_(True),
                        User.role.has(Role.key == "lab_supervisor"),
                    )
                ),
            )
        assignments = db.scalars(
            approvers_stmt.order_by(
                FacilityBackupApprover.created_at.desc(),
                FacilityBackupApprover.id.desc(),
            )
        ).all()
        backup_approvers = [build_backup_approver_response(item) for item in assignments]

    base = build_facility_response(facility, lat, lng)
    return FacilityDetailResponse(**base.model_dump(), backup_approvers=backup_approvers)


def _check_facility_uniqueness(
    db: Session,
    *,
    code: str | None = None,
    dhis2_org_unit_id: str | None = None,
    exclude_facility_id: uuid.UUID | None = None,
) -> None:
    if code is not None:
        code_stmt = select(Facility.id).where(func.lower(Facility.code) == code.lower())
        if exclude_facility_id is not None:
            code_stmt = code_stmt.where(Facility.id != exclude_facility_id)
        if db.scalar(code_stmt.limit(1)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A facility with that code already exists.",
            )

    if dhis2_org_unit_id is not None:
        dhis2_stmt = select(Facility.id).where(
            Facility.dhis2_org_unit_id == dhis2_org_unit_id
        )
        if exclude_facility_id is not None:
            dhis2_stmt = dhis2_stmt.where(Facility.id != exclude_facility_id)
        if db.scalar(dhis2_stmt.limit(1)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A facility with that DHIS2 org unit ID already exists.",
            )


def create_facility(
    db: Session,
    payload: FacilityCreate,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> FacilityResponse:
    _check_facility_uniqueness(
        db,
        code=payload.code,
        dhis2_org_unit_id=payload.dhis2_org_unit_id,
    )

    location = (
        build_point_wkt(payload.lat, payload.lng)
        if payload.lat is not None and payload.lng is not None
        else None
    )
    facility = Facility(
        code=payload.code,
        name=payload.name,
        facility_type=payload.facility_type,
        ward=payload.ward,
        dhis2_org_unit_id=payload.dhis2_org_unit_id,
        location=location,
        is_pilot=payload.is_pilot,
        is_active=payload.is_active,
    )
    db.add(facility)
    try:
        db.flush()
        record_audit_event(
            db,
            action=AUDIT_ACTION_FACILITY_CREATED,
            resource_type="facility",
            actor_user_id=actor_user.id,
            resource_id=facility.id,
            facility_id=facility.id,
            ip_address=ip_address,
            metadata={
                "facility_code": facility.code,
                "facility_type": facility.facility_type,
                "is_pilot": facility.is_pilot,
                "is_active": facility.is_active,
            },
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A facility with that code or DHIS2 org unit ID already exists.",
        ) from exc

    loaded = _fetch_facility_with_coords(db, facility.id)
    assert loaded is not None
    return build_facility_response(loaded[0], loaded[1], loaded[2])


def update_facility(
    db: Session,
    facility_id: uuid.UUID,
    payload: FacilityUpdate,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> FacilityResponse:
    loaded = _fetch_facility_with_coords(db, facility_id)
    if loaded is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facility not found.",
        )

    facility, current_lat, current_lng = loaded
    updates: dict[str, Any] = payload.model_dump(exclude_unset=True)
    if not updates:
        return build_facility_response(facility, current_lat, current_lng)

    _check_facility_uniqueness(
        db,
        code=updates.get("code"),
        dhis2_org_unit_id=updates.get("dhis2_org_unit_id"),
        exclude_facility_id=facility.id,
    )

    if "code" in updates:
        facility.code = updates["code"]
    if "name" in updates:
        facility.name = updates["name"]
    if "facility_type" in updates:
        facility.facility_type = updates["facility_type"]
    if "ward" in updates:
        facility.ward = updates["ward"]
    if "dhis2_org_unit_id" in updates:
        facility.dhis2_org_unit_id = updates["dhis2_org_unit_id"]
    if "is_pilot" in updates:
        facility.is_pilot = updates["is_pilot"]
    if "is_active" in updates:
        facility.is_active = updates["is_active"]
    if "lat" in updates and "lng" in updates:
        if updates["lat"] is not None and updates["lng"] is not None:
            facility.location = build_point_wkt(updates["lat"], updates["lng"])
        else:
            facility.location = None

    try:
        record_audit_event(
            db,
            action=AUDIT_ACTION_FACILITY_UPDATED,
            resource_type="facility",
            actor_user_id=actor_user.id,
            resource_id=facility.id,
            facility_id=facility.id,
            ip_address=ip_address,
            metadata={
                "facility_code": facility.code,
                "changed_fields": sorted(updates.keys()),
            },
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Facility update violated a uniqueness constraint.",
        ) from exc

    reloaded = _fetch_facility_with_coords(db, facility.id)
    assert reloaded is not None
    return build_facility_response(reloaded[0], reloaded[1], reloaded[2])


def _validate_backup_approver_candidate(user: User, facility_id: uuid.UUID) -> None:
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Backup approver must be an active user.",
        )
    if user.role.key != "lab_supervisor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Backup approver must have the 'lab_supervisor' role.",
        )
    if user.facility_id == facility_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is already assigned to this facility as their primary facility.",
        )


def create_backup_approver(
    db: Session,
    facility_id: uuid.UUID,
    payload: BackupApproverCreate,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> BackupApproverResponse:
    existing_facility_id = db.scalar(
        select(Facility.id).where(Facility.id == facility_id).limit(1)
    )
    if existing_facility_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Facility not found.",
        )

    target_user = db.scalar(
        select(User).options(joinedload(User.role)).where(User.id == payload.user_id)
    )
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    _validate_backup_approver_candidate(target_user, facility_id)

    existing_assignment_id = db.scalar(
        select(FacilityBackupApprover.id)
        .where(
            FacilityBackupApprover.facility_id == facility_id,
            FacilityBackupApprover.user_id == target_user.id,
        )
        .limit(1)
    )
    if existing_assignment_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already assigned as a backup approver for this facility.",
        )

    assignment = FacilityBackupApprover(
        facility_id=facility_id,
        user_id=target_user.id,
        assigned_by_user_id=actor_user.id,
        is_active=payload.is_active,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
    )
    db.add(assignment)
    try:
        db.flush()
        record_audit_event(
            db,
            action=AUDIT_ACTION_BACKUP_APPROVER_ASSIGNED,
            resource_type="facility_backup_approver",
            actor_user_id=actor_user.id,
            resource_id=assignment.id,
            facility_id=facility_id,
            ip_address=ip_address,
            metadata={
                "user_id": assignment.user_id,
                "is_active": assignment.is_active,
                "starts_at": assignment.starts_at,
                "ends_at": assignment.ends_at,
            },
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already assigned as a backup approver for this facility.",
        ) from exc

    loaded = db.scalar(
        select(FacilityBackupApprover)
        .options(joinedload(FacilityBackupApprover.user))
        .where(FacilityBackupApprover.id == assignment.id)
    )
    assert loaded is not None
    return build_backup_approver_response(loaded)


def update_backup_approver(
    db: Session,
    facility_id: uuid.UUID,
    assignment_id: uuid.UUID,
    payload: BackupApproverUpdate,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> BackupApproverResponse:
    assignment = db.scalar(
        select(FacilityBackupApprover)
        .options(joinedload(FacilityBackupApprover.user).joinedload(User.role))
        .where(
            FacilityBackupApprover.id == assignment_id,
            FacilityBackupApprover.facility_id == facility_id,
        )
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Backup approver assignment not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return build_backup_approver_response(assignment)

    effective_starts_at = _normalize_utc(
        updates["starts_at"] if "starts_at" in updates else assignment.starts_at
    )
    effective_ends_at = _normalize_utc(
        updates["ends_at"] if "ends_at" in updates else assignment.ends_at
    )
    if (
        effective_starts_at is not None
        and effective_ends_at is not None
        and effective_starts_at > effective_ends_at
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="starts_at cannot be after ends_at.",
        )

    effective_is_active = (
        updates["is_active"] if "is_active" in updates else assignment.is_active
    )
    if effective_is_active:
        _validate_backup_approver_candidate(assignment.user, facility_id)

    if "is_active" in updates:
        assignment.is_active = updates["is_active"]
    if "starts_at" in updates:
        assignment.starts_at = effective_starts_at
    if "ends_at" in updates:
        assignment.ends_at = effective_ends_at

    record_audit_event(
        db,
        action=AUDIT_ACTION_BACKUP_APPROVER_UPDATED,
        resource_type="facility_backup_approver",
        actor_user_id=actor_user.id,
        resource_id=assignment.id,
        facility_id=facility_id,
        ip_address=ip_address,
        metadata={
            "user_id": assignment.user_id,
            "changed_fields": sorted(updates.keys()),
            "is_active": assignment.is_active,
        },
        commit=False,
    )
    db.commit()

    reloaded = db.scalar(
        select(FacilityBackupApprover)
        .options(joinedload(FacilityBackupApprover.user))
        .where(FacilityBackupApprover.id == assignment.id)
    )
    assert reloaded is not None
    return build_backup_approver_response(reloaded)


def delete_backup_approver(
    db: Session,
    facility_id: uuid.UUID,
    assignment_id: uuid.UUID,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> None:
    assignment = db.scalar(
        select(FacilityBackupApprover).where(
            FacilityBackupApprover.id == assignment_id,
            FacilityBackupApprover.facility_id == facility_id,
        )
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Backup approver assignment not found.",
        )

    target_user_id = assignment.user_id
    db.delete(assignment)
    db.flush()
    record_audit_event(
        db,
        action=AUDIT_ACTION_BACKUP_APPROVER_REMOVED,
        resource_type="facility_backup_approver",
        actor_user_id=actor_user.id,
        resource_id=assignment_id,
        facility_id=facility_id,
        ip_address=ip_address,
        metadata={"user_id": target_user_id},
        commit=False,
    )
    db.commit()
