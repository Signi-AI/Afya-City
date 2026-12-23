import uuid
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import TOKEN_TYPE_ACCESS
from app.models.auth import FacilityBackupApprover, User
from app.services.auth import BEARER_AUTH_HEADERS, authenticate_token

bearer_scheme = HTTPBearer(auto_error=False)


def require_bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
            headers=BEARER_AUTH_HEADERS,
        )
    return credentials.credentials


def get_current_user(
    token: Annotated[str, Depends(require_bearer_token)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    principal = authenticate_token(db, token, allowed_token_types={TOKEN_TYPE_ACCESS})
    return principal.user


class RoleChecker:
    # Explicit allowlist only: admin never receives an implicit bypass.
    def __init__(self, allowed_roles: Collection[str]) -> None:
        normalized = frozenset(role.strip() for role in allowed_roles if role.strip())
        if not normalized:
            raise ValueError("RoleChecker requires at least one allowed role.")
        self.allowed_roles = normalized

    def __call__(self, current_user: Annotated[User, Depends(get_current_user)]) -> User:
        if current_user.role.key not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this action.",
            )
        return current_user


def ensure_facility_access(
    user: User,
    target_facility_id: uuid.UUID,
    *,
    db: Session | None = None,
    allow_backup_approver: bool = False,
) -> None:
    if not user.role.is_facility_scoped:
        return
    if user.facility_id == target_facility_id:
        return

    if (
        allow_backup_approver
        and db is not None
        and user.is_active
        and user.role.key == "lab_supervisor"
    ):
        now = datetime.now(UTC)
        backup_assignment_id = db.scalar(
            select(FacilityBackupApprover.id)
            .where(
                FacilityBackupApprover.facility_id == target_facility_id,
                FacilityBackupApprover.user_id == user.id,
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
            .limit(1)
        )
        if backup_assignment_id is not None:
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied for this facility.",
    )
