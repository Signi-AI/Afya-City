from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography, WKBElement
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.mixins import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.auth import FacilityBackupApprover, User
    from app.models.ingestion import LabRecord, UploadBatch
    from app.models.surveillance import Alert


class Facility(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "facilities"
    __table_args__ = (
        CheckConstraint(
            "facility_type IN ('hospital', 'health_centre', 'dispensary')",
            name="valid_facility_type",
        ),
    )

    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    facility_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ward: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dhis2_org_unit_id: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
        index=True,
    )
    location: Mapped[WKBElement | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=True),
        nullable=True,
    )
    is_pilot: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    users: Mapped[list[User]] = relationship("User", back_populates="facility")
    backup_approvers: Mapped[list[FacilityBackupApprover]] = relationship(
        "FacilityBackupApprover",
        back_populates="facility",
    )
    upload_batches: Mapped[list[UploadBatch]] = relationship(
        "UploadBatch",
        back_populates="facility",
    )
    lab_records: Mapped[list[LabRecord]] = relationship("LabRecord", back_populates="facility")
    alerts: Mapped[list[Alert]] = relationship("Alert", back_populates="facility")


class DHIS2SyncLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "dhis2_sync_logs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('success', 'failed', 'skipped')",
            name="valid_sync_status",
        ),
    )

    adapter_name: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="mock",
        server_default=text("'mock'"),
    )
    operation: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    period_key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    records_processed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    payload_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
