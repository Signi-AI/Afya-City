import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.security import hash_password
from app.models.auth import Role, User
from app.models.facility import Facility
from app.schemas.pagination import PaginatedResponse, PaginationParams, compute_total_pages
from app.schemas.users import UserCreate, UserResponse, UserUpdate
from app.services.audit import (
    AUDIT_ACTION_USER_CREATED,
    AUDIT_ACTION_USER_TOTP_RESET,
    AUDIT_ACTION_USER_UPDATED,
    record_audit_event,
)

USER_SORT_COLUMNS = {
    "created_at": User.created_at,
    "username": User.username,
    "email": User.email,
    "full_name": User.full_name,
    "last_login_at": User.last_login_at,
}


def build_user_response(user: User) -> UserResponse:
    return UserResponse(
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
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def _escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _validate_role_and_facility(
    db: Session,
    role_key: str,
    facility_id: uuid.UUID | None,
) -> Role:
    normalized_role_key = role_key.strip().lower()
    role = db.scalar(select(Role).where(Role.key == normalized_role_key))
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown role '{normalized_role_key}'.",
        )

    if role.is_facility_scoped and facility_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Facility assignment is required for facility-scoped roles.",
        )

    if not role.is_facility_scoped and facility_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="City-wide and system roles cannot be assigned to a single facility.",
        )

    if facility_id is not None:
        existing_facility_id = db.scalar(
            select(Facility.id).where(Facility.id == facility_id).limit(1)
        )
        if existing_facility_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Facility not found.",
            )

    return role


def _compute_user_status_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(User.is_active, func.count(User.id)).group_by(User.is_active)).all()
    active_count = 0
    inactive_count = 0
    for is_active, count in rows:
        if is_active:
            active_count = int(count)
        else:
            inactive_count = int(count)
    return {
        "all": active_count + inactive_count,
        "active": active_count,
        "inactive": inactive_count,
    }


def create_user(
    db: Session,
    payload: UserCreate,
    *,
    actor_user: User | None = None,
    ip_address: str | None = None,
) -> UserResponse:
    role = _validate_role_and_facility(db, payload.role_key, payload.facility_id)
    normalized_email = str(payload.email).strip().lower()

    duplicate_user = db.scalar(
        select(User.id).where(
            or_(
                func.lower(User.username) == payload.username.lower(),
                func.lower(User.email) == normalized_email,
            )
        )
    )
    if duplicate_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that username or email already exists.",
        )

    user = User(
        username=payload.username,
        email=normalized_email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role_id=role.id,
        facility_id=payload.facility_id,
        totp_secret_encrypted=None,
        totp_enabled=False,
        is_active=payload.is_active,
    )
    db.add(user)
    try:
        db.flush()
        record_audit_event(
            db,
            action=AUDIT_ACTION_USER_CREATED,
            resource_type="user",
            actor_user_id=actor_user.id if actor_user is not None else None,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=ip_address,
            metadata={"role_key": role.key, "is_active": user.is_active},
            commit=False,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that username or email already exists.",
        ) from exc

    loaded_user = db.scalar(select(User).options(joinedload(User.role)).where(User.id == user.id))
    assert loaded_user is not None
    return build_user_response(loaded_user)


def list_users(
    db: Session,
    pagination: PaginationParams,
    *,
    role: str | None = None,
    facility_id: uuid.UUID | None = None,
    is_active: bool | None = None,
) -> PaginatedResponse[UserResponse]:
    sort_column = USER_SORT_COLUMNS.get(pagination.sort_by)
    if sort_column is None:
        allowed = ", ".join(sorted(USER_SORT_COLUMNS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by '{pagination.sort_by}'. Allowed values: {allowed}.",
        )

    filtered_stmt = select(User)
    if role and role.strip():
        filtered_stmt = filtered_stmt.where(User.role.has(Role.key == role.strip().lower()))
    if facility_id is not None:
        filtered_stmt = filtered_stmt.where(User.facility_id == facility_id)
    if is_active is not None:
        filtered_stmt = filtered_stmt.where(User.is_active.is_(is_active))
    if pagination.search:
        escaped_pattern = f"%{_escape_like_pattern(pagination.search)}%"
        filtered_stmt = filtered_stmt.where(
            or_(
                User.username.ilike(escaped_pattern, escape="\\"),
                User.email.ilike(escaped_pattern, escape="\\"),
                User.full_name.ilike(escaped_pattern, escape="\\"),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(filtered_stmt.subquery())) or 0)
    counts = _compute_user_status_counts(db)

    if pagination.order == "asc":
        order_clauses = (sort_column.asc(), User.id.asc())
    else:
        order_clauses = (sort_column.desc(), User.id.desc())

    users = db.scalars(
        filtered_stmt.options(joinedload(User.role))
        .order_by(*order_clauses)
        .offset(pagination.offset)
        .limit(pagination.limit)
    ).all()

    return PaginatedResponse[UserResponse](
        items=[build_user_response(user) for user in users],
        total=total,
        total_pages=compute_total_pages(total, pagination.limit),
        page=pagination.page,
        limit=pagination.limit,
        counts=counts,
    )


def update_user(
    db: Session,
    user_id: uuid.UUID,
    payload: UserUpdate,
    *,
    actor_user: User,
    ip_address: str | None = None,
) -> UserResponse:
    user = db.scalar(select(User).options(joinedload(User.role)).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return build_user_response(user)

    if user.id == actor_user.id:
        if updates.get("is_active") is False:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own account.",
            )
        if "role_key" in updates and updates["role_key"].strip().lower() != "admin":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot remove their own admin role.",
            )

    effective_role_key = updates.get("role_key", user.role.key)
    effective_facility_id = (
        updates["facility_id"] if "facility_id" in updates else user.facility_id
    )
    validated_role = _validate_role_and_facility(db, effective_role_key, effective_facility_id)

    if "full_name" in updates:
        user.full_name = updates["full_name"]
    if "role_key" in updates:
        user.role_id = validated_role.id
    if "facility_id" in updates:
        user.facility_id = updates["facility_id"]
    if "is_active" in updates:
        user.is_active = updates["is_active"]
    reset_totp_requested = updates.get("reset_totp") is True
    if reset_totp_requested:
        user.totp_secret_encrypted = None
        user.totp_enabled = False

    changed_fields = sorted(key for key in updates if key != "reset_totp")
    try:
        record_audit_event(
            db,
            action=AUDIT_ACTION_USER_UPDATED,
            resource_type="user",
            actor_user_id=actor_user.id,
            resource_id=user.id,
            facility_id=user.facility_id,
            ip_address=ip_address,
            metadata={"changed_fields": changed_fields, "reset_totp": reset_totp_requested},
            commit=False,
        )
        if reset_totp_requested:
            record_audit_event(
                db,
                action=AUDIT_ACTION_USER_TOTP_RESET,
                resource_type="user",
                actor_user_id=actor_user.id,
                resource_id=user.id,
                facility_id=user.facility_id,
                ip_address=ip_address,
                commit=False,
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User update violated a uniqueness constraint.",
        ) from exc

    loaded_user = db.scalar(select(User).options(joinedload(User.role)).where(User.id == user_id))
    assert loaded_user is not None
    return build_user_response(loaded_user)
