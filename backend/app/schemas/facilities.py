import math
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

FacilityType = Literal["hospital", "health_centre", "dispensary"]

NON_NULLABLE_FACILITY_UPDATE_FIELDS = (
    "code",
    "name",
    "facility_type",
    "is_pilot",
    "is_active",
)


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _normalize_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _reject_bool_coordinate(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Coordinate must be a numeric value, not a boolean.")
    return value


def _validate_coordinates_pair(lat: float | None, lng: float | None) -> None:
    if (lat is None) != (lng is None):
        raise ValueError("lat and lng must both be provided or both be null.")
    if lat is not None and not math.isfinite(lat):
        raise ValueError("lat must be a finite number.")
    if lng is not None and not math.isfinite(lng):
        raise ValueError("lng must be a finite number.")


class FacilityCreate(BaseModel):
    code: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
    ]
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    facility_type: FacilityType
    ward: Annotated[str, StringConstraints(max_length=100)] | None = None
    dhis2_org_unit_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    is_pilot: bool = False
    is_active: bool = True

    @field_validator("code")
    @classmethod
    def validate_code_has_no_whitespace(cls, value: str) -> str:
        if any(char.isspace() for char in value):
            raise ValueError("Facility code cannot contain whitespace.")
        return value

    @field_validator("ward", mode="before")
    @classmethod
    def normalize_ward(cls, value: object) -> object:
        if isinstance(value, str):
            return _normalize_optional_text(value)
        return value

    @field_validator("dhis2_org_unit_id", mode="before")
    @classmethod
    def normalize_dhis2_org_unit_id(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = _normalize_optional_text(value)
            if normalized is not None and any(char.isspace() for char in normalized):
                raise ValueError("dhis2_org_unit_id cannot contain whitespace.")
            return normalized
        return value

    @field_validator("lat", "lng", mode="before")
    @classmethod
    def reject_bool_coordinates(cls, value: object) -> object:
        return _reject_bool_coordinate(value)

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> "FacilityCreate":
        _validate_coordinates_pair(self.lat, self.lng)
        return self


class FacilityUpdate(BaseModel):
    code: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
        ]
        | None
    ) = None
    name: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
        ]
        | None
    ) = None
    facility_type: FacilityType | None = None
    ward: Annotated[str, StringConstraints(max_length=100)] | None = None
    dhis2_org_unit_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0, allow_inf_nan=False)
    is_pilot: bool | None = None
    is_active: bool | None = None

    @field_validator("code")
    @classmethod
    def validate_code_has_no_whitespace(cls, value: str | None) -> str | None:
        if value is not None and any(char.isspace() for char in value):
            raise ValueError("Facility code cannot contain whitespace.")
        return value

    @field_validator("ward", mode="before")
    @classmethod
    def normalize_ward(cls, value: object) -> object:
        if isinstance(value, str):
            return _normalize_optional_text(value)
        return value

    @field_validator("dhis2_org_unit_id", mode="before")
    @classmethod
    def normalize_dhis2_org_unit_id(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = _normalize_optional_text(value)
            if normalized is not None and any(char.isspace() for char in normalized):
                raise ValueError("dhis2_org_unit_id cannot contain whitespace.")
            return normalized
        return value

    @field_validator("lat", "lng", mode="before")
    @classmethod
    def reject_bool_coordinates(cls, value: object) -> object:
        return _reject_bool_coordinate(value)

    @model_validator(mode="after")
    def validate_partial_update_fields(self) -> "FacilityUpdate":
        for field_name in NON_NULLABLE_FACILITY_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")

        lat_set = "lat" in self.model_fields_set
        lng_set = "lng" in self.model_fields_set
        if lat_set != lng_set:
            raise ValueError("lat and lng must both be provided when updating coordinates.")
        if lat_set and lng_set:
            _validate_coordinates_pair(self.lat, self.lng)
        return self


class BackupApproverCreate(BaseModel):
    user_id: uuid.UUID
    is_active: bool = True
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize_timestamps_utc(cls, value: datetime | None) -> datetime | None:
        return _normalize_utc(value)

    @model_validator(mode="after")
    def validate_active_window(self) -> "BackupApproverCreate":
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.starts_at > self.ends_at
        ):
            raise ValueError("starts_at cannot be after ends_at.")
        return self


class BackupApproverUpdate(BaseModel):
    is_active: bool | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize_timestamps_utc(cls, value: datetime | None) -> datetime | None:
        return _normalize_utc(value)

    @model_validator(mode="after")
    def validate_partial_update(self) -> "BackupApproverUpdate":
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("is_active cannot be null.")
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.starts_at > self.ends_at
        ):
            raise ValueError("starts_at cannot be after ends_at.")
        return self


class BackupApproverResponse(BaseModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    user_id: uuid.UUID
    user_username: str
    user_full_name: str
    user_email: str
    assigned_by_user_id: uuid.UUID | None
    is_active: bool
    starts_at: datetime | None
    ends_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FacilityResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    facility_type: FacilityType
    ward: str | None
    dhis2_org_unit_id: str | None
    lat: float | None
    lng: float | None
    is_pilot: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FacilityDetailResponse(FacilityResponse):
    backup_approvers: list[BackupApproverResponse] = Field(default_factory=list)
