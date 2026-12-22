import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rbac import RoleChecker
from app.models.auth import User
from app.schemas.audit import AuditLogResponse
from app.schemas.pagination import PaginatedResponse, PaginationParams
from app.services.audit import list_audit_logs

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])
require_audit_reader = RoleChecker(["admin", "evaluator"])


@router.get("", response_model=PaginatedResponse[AuditLogResponse])
def list_audit_logs_endpoint(
    pagination: Annotated[PaginationParams, Depends()],
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_audit_reader)],
    action: Annotated[str | None, Query()] = None,
    resource_type: Annotated[str | None, Query()] = None,
    facility_id: Annotated[uuid.UUID | None, Query()] = None,
    actor_user_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
) -> PaginatedResponse[AuditLogResponse]:
    _ = current_user
    return list_audit_logs(
        db,
        pagination,
        action=action,
        resource_type=resource_type,
        facility_id=facility_id,
        actor_user_id=actor_user_id,
        date_from=date_from,
        date_to=date_to,
    )
