import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rbac import RoleChecker
from app.models.auth import User
from app.schemas.pagination import PaginatedResponse, PaginationParams
from app.schemas.users import UserCreate, UserResponse, UserUpdate
from app.services.users import create_user, list_users, update_user

router = APIRouter(prefix="/users", tags=["users"])
require_admin = RoleChecker(["admin"])


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(
    payload: UserCreate,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> UserResponse:
    _ = admin_user
    return create_user(db, payload)


@router.get("", response_model=PaginatedResponse[UserResponse])
def list_users_endpoint(
    pagination: Annotated[PaginationParams, Depends()],
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
    role: Annotated[str | None, Query()] = None,
    facility_id: Annotated[uuid.UUID | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> PaginatedResponse[UserResponse]:
    _ = admin_user
    return list_users(
        db,
        pagination,
        role=role,
        facility_id=facility_id,
        is_active=is_active,
    )


@router.patch("/{user_id}", response_model=UserResponse)
def update_user_endpoint(
    user_id: uuid.UUID,
    payload: UserUpdate,
    db: Annotated[Session, Depends(get_db)],
    admin_user: Annotated[User, Depends(require_admin)],
) -> UserResponse:
    return update_user(db, user_id, payload, actor_user=admin_user)
