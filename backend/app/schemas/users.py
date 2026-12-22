import uuid
from datetime import datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

NON_NULLABLE_UPDATE_FIELDS = ("full_name", "role_key", "is_active")


class UserCreate(BaseModel):
    username: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=3, max_length=64),
    ]
    email: EmailStr
    full_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
    ]
    password: str = Field(min_length=8, max_length=255)
    role_key: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
    ]
    facility_id: uuid.UUID | None = None
    is_active: bool = True

    @field_validator("username")
    @classmethod
    def validate_username_has_no_whitespace(cls, value: str) -> str:
        if any(char.isspace() for char in value):
            raise ValueError("Username cannot contain whitespace.")
        return value


class UserUpdate(BaseModel):
    full_name: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
        ]
        | None
    ) = None
    role_key: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
        ]
        | None
    ) = None
    facility_id: uuid.UUID | None = None
    is_active: bool | None = None
    reset_totp: bool | None = None

    @model_validator(mode="after")
    def reject_null_for_non_nullable_fields(self) -> "UserUpdate":
        for field_name in NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class UserResponse(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    full_name: str
    role_key: str
    role_name: str
    facility_id: uuid.UUID | None
    is_active: bool
    requires_totp: bool
    totp_enabled: bool
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
