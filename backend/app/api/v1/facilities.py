import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rate_limit import extract_client_ip
from app.core.rbac import RoleChecker
from app.models.auth import User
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
from app.schemas.pagination import PaginatedResponse, PaginationParams
from app.services.facilities import (
    create_backup_approver,
    create_facility,
    delete_backup_approver,
    get_facility_detail,
    list_facilities,
    update_backup_approver,
    update_facility,
)

ALL_AUTHENTICATED_ROLES = (
    "lab_tech",
    "lab_supervisor",
    "facility_manager",
    "cmoh",
    "city_health_staff",
    "clinician",
    "admin",
    "evaluator",
)

router = APIRouter(prefix="/facilities", tags=["facilities"])
require_facility_reader = RoleChecker(ALL_AUTHENTICATED_ROLES)
require_admin = RoleChecker(["admin"])


@router.get("", response_model=PaginatedResponse[FacilityResponse])
def list_facilities_endpoint(
    pagination: Annotated[PaginationParams, Depends()],
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_facility_reader)],
    facility_type: Annotated[FacilityType | None, Query()] = None,
    is_pilot: Annotated[bool | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> PaginatedResponse[FacilityResponse]:
    return list_facilities(
        db,
        pagination,
        current_user=current_user,
        facility_type=facility_type,
        is_pilot=is_pilot,
        is_active=is_active,
    )


@router.get("/{facility_id}", response_model=FacilityDetailResponse)
def get_facility_endpoint(
    facility_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_facility_reader)],
) -> FacilityDetailResponse:
    return get_facility_detail(db, facility_id, current_user=current_user)


@router.post("", response_model=FacilityResponse, status_code=status.HTTP_201_CREATED)
def create_facility_endpoint(
    payload: FacilityCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> FacilityResponse:
    return create_facility(
        db,
        payload,
        actor_user=admin_user,
        ip_address=extract_client_ip(request),
    )


@router.patch("/{facility_id}", response_model=FacilityResponse)
def update_facility_endpoint(
    facility_id: uuid.UUID,
    payload: FacilityUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> FacilityResponse:
    return update_facility(
        db,
        facility_id,
        payload,
        actor_user=admin_user,
        ip_address=extract_client_ip(request),
    )


@router.post(
    "/{facility_id}/backup-approvers",
    response_model=BackupApproverResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_backup_approver_endpoint(
    facility_id: uuid.UUID,
    payload: BackupApproverCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> BackupApproverResponse:
    return create_backup_approver(
        db,
        facility_id,
        payload,
        actor_user=admin_user,
        ip_address=extract_client_ip(request),
    )


@router.patch(
    "/{facility_id}/backup-approvers/{assignment_id}",
    response_model=BackupApproverResponse,
)
def update_backup_approver_endpoint(
    facility_id: uuid.UUID,
    assignment_id: uuid.UUID,
    payload: BackupApproverUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> BackupApproverResponse:
    return update_backup_approver(
        db,
        facility_id,
        assignment_id,
        payload,
        actor_user=admin_user,
        ip_address=extract_client_ip(request),
    )


@router.delete(
    "/{facility_id}/backup-approvers/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def delete_backup_approver_endpoint(
    facility_id: uuid.UUID,
    assignment_id: uuid.UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> Response:
    delete_backup_approver(
        db,
        facility_id,
        assignment_id,
        actor_user=admin_user,
        ip_address=extract_client_ip(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
