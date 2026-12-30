import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.governance import AuditLog
from app.schemas.audit import AuditLogResponse
from app.schemas.pagination import PaginatedResponse, PaginationParams, compute_total_pages

AUDIT_ACTION_LOGIN_SUCCESS = "auth.login_success"
AUDIT_ACTION_LOGIN_MFA_CHALLENGE = "auth.login_mfa_challenge"
AUDIT_ACTION_LOGIN_FAILED = "auth.login_failed"
AUDIT_ACTION_LOGIN_BLOCKED_INACTIVE = "auth.login_blocked_inactive"
AUDIT_ACTION_TOTP_SETUP = "auth.totp_setup"
AUDIT_ACTION_TOTP_VERIFY_SUCCESS = "auth.totp_verify_success"
AUDIT_ACTION_TOTP_VERIFY_FAILED = "auth.totp_verify_failed"
AUDIT_ACTION_LOGOUT = "auth.logout"
AUDIT_ACTION_USER_CREATED = "user.created"
AUDIT_ACTION_USER_UPDATED = "user.updated"
AUDIT_ACTION_USER_TOTP_RESET = "user.totp_reset"
AUDIT_ACTION_FACILITY_CREATED = "facility.created"
AUDIT_ACTION_FACILITY_UPDATED = "facility.updated"
AUDIT_ACTION_BACKUP_APPROVER_ASSIGNED = "facility.backup_approver_assigned"
AUDIT_ACTION_BACKUP_APPROVER_UPDATED = "facility.backup_approver_updated"
AUDIT_ACTION_BACKUP_APPROVER_REMOVED = "facility.backup_approver_removed"
AUDIT_ACTION_UPLOAD_INIT = "upload.init"
AUDIT_ACTION_UPLOAD_COMPLETED = "upload.completed"
AUDIT_ACTION_UPLOAD_ABORTED = "upload.aborted"
AUDIT_ACTION_BATCH_SCRUBBED = "batch.scrubbed"
AUDIT_ACTION_BATCH_PARSE_FAILED = "batch.parse_failed"
AUDIT_ACTION_BATCH_REPROCESS_REQUESTED = "batch.reprocess_requested"

AUDIT_SORT_COLUMNS = {
    "created_at": AuditLog.created_at,
    "action": AuditLog.action,
    "resource_type": AuditLog.resource_type,
}

_FORBIDDEN_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "salt",
    "provisioning_uri",
    "otp_code",
    "totp_code",
    "patient_name",
    "phone",
    "lab_number",
    "scrubbed_text",
    "raw_text",
)
_EXACT_FORBIDDEN_KEYS = frozenset({"code"})
_JWT_PATTERN = re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")


def _is_forbidden_key(key: str) -> bool:
    normalized = key.strip().lower()
    if normalized in _EXACT_FORBIDDEN_KEYS:
        return True
    return any(fragment in normalized for fragment in _FORBIDDEN_KEY_FRAGMENTS)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.lower().startswith("bearer "):
            return "[REDACTED]"
        if stripped.lower().startswith("otpauth://"):
            return "[REDACTED]"
        if _JWT_PATTERN.match(stripped):
            return "[REDACTED]"
        return value
    if isinstance(value, dict):
        return {
            str(sub_key): _sanitize_value(sub_value)
            for sub_key, sub_value in value.items()
            if not _is_forbidden_key(str(sub_key))
        }
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value


def sanitize_audit_metadata(metadata: dict[str, Any] | None) -> dict[str, Any] | None:
    if metadata is None:
        return None
    sanitized = _sanitize_value(metadata)
    if not isinstance(sanitized, dict) or not sanitized:
        return None
    return sanitized


def record_audit_event(
    db: Session,
    *,
    action: str,
    resource_type: str,
    actor_user_id: uuid.UUID | None = None,
    resource_id: str | uuid.UUID | None = None,
    facility_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> AuditLog:
    normalized_resource_id = str(resource_id).strip()[:64] if resource_id is not None else None
    normalized_ip = ip_address.strip()[:64] if ip_address and ip_address.strip() else None

    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action.strip()[:100],
        resource_type=resource_type.strip()[:64],
        resource_id=normalized_resource_id or None,
        facility_id=facility_id,
        ip_address=normalized_ip,
        metadata_json=sanitize_audit_metadata(metadata),
    )
    db.add(entry)
    if commit:
        db.commit()
    else:
        db.flush()
    return entry


def _escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _compute_audit_resource_counts(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(AuditLog.resource_type, func.count(AuditLog.id)).group_by(AuditLog.resource_type)
    ).all()
    counts: dict[str, int] = {}
    total = 0
    for resource_type, count in rows:
        int_count = int(count)
        counts[str(resource_type)] = int_count
        total += int_count
    return {"all": total, **counts}


def list_audit_logs(
    db: Session,
    pagination: PaginationParams,
    *,
    action: str | None = None,
    resource_type: str | None = None,
    facility_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> PaginatedResponse[AuditLogResponse]:
    sort_column = AUDIT_SORT_COLUMNS.get(pagination.sort_by)
    if sort_column is None:
        allowed = ", ".join(sorted(AUDIT_SORT_COLUMNS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by '{pagination.sort_by}'. Allowed values: {allowed}.",
        )

    normalized_from = _normalize_utc(date_from) if date_from is not None else None
    normalized_to = _normalize_utc(date_to) if date_to is not None else None
    if (
        normalized_from is not None
        and normalized_to is not None
        and normalized_from > normalized_to
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to.",
        )

    filtered_stmt = select(AuditLog)
    if action and action.strip():
        filtered_stmt = filtered_stmt.where(AuditLog.action == action.strip())
    if resource_type and resource_type.strip():
        filtered_stmt = filtered_stmt.where(AuditLog.resource_type == resource_type.strip())
    if facility_id is not None:
        filtered_stmt = filtered_stmt.where(AuditLog.facility_id == facility_id)
    if actor_user_id is not None:
        filtered_stmt = filtered_stmt.where(AuditLog.actor_user_id == actor_user_id)
    if normalized_from is not None:
        filtered_stmt = filtered_stmt.where(AuditLog.created_at >= normalized_from)
    if normalized_to is not None:
        filtered_stmt = filtered_stmt.where(AuditLog.created_at <= normalized_to)
    if pagination.search:
        escaped_pattern = f"%{_escape_like_pattern(pagination.search)}%"
        filtered_stmt = filtered_stmt.where(
            or_(
                AuditLog.action.ilike(escaped_pattern, escape="\\"),
                AuditLog.resource_type.ilike(escaped_pattern, escape="\\"),
                AuditLog.resource_id.ilike(escaped_pattern, escape="\\"),
                AuditLog.ip_address.ilike(escaped_pattern, escape="\\"),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(filtered_stmt.subquery())) or 0)
    counts = _compute_audit_resource_counts(db)

    if pagination.order == "asc":
        order_clauses = (sort_column.asc(), AuditLog.id.asc())
    else:
        order_clauses = (sort_column.desc(), AuditLog.id.desc())

    entries = db.scalars(
        filtered_stmt.order_by(*order_clauses)
        .offset(pagination.offset)
        .limit(pagination.limit)
    ).all()

    return PaginatedResponse[AuditLogResponse](
        items=[AuditLogResponse.model_validate(entry) for entry in entries],
        total=total,
        total_pages=compute_total_pages(total, pagination.limit),
        page=pagination.page,
        limit=pagination.limit,
        counts=counts,
    )
