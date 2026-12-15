from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.mixins import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.auth import User
    from app.models.facility import Facility
    from app.models.governance import AICallLog
    from app.models.vocabulary import Antibiotic, Organism, Specimen


class UploadBatch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "upload_batches"
    __table_args__ = (
        CheckConstraint(
            "upload_state IN ('uploading', 'completed', 'failed', 'aborted')",
            name="valid_upload_state",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'parsing', 'scrubbed', 'extracting', "
            "'needs_review', 'approved', 'rejected')",
            name="valid_batch_status",
        ),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    report_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="amr_culture",
        server_default=text("'amr_culture'"),
        index=True,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    encrypted_storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    total_chunks: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    upload_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="uploading",
        server_default=text("'uploading'"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="uploaded",
        server_default=text("'uploaded'"),
        index=True,
    )
    reporting_week_start: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    scrub_report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    scrubbed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_delete_after: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    raw_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    facility: Mapped[Facility] = relationship("Facility", back_populates="upload_batches")
    uploaded_by: Mapped[User] = relationship("User", foreign_keys=[uploaded_by_user_id])
    approved_by: Mapped[User | None] = relationship("User", foreign_keys=[approved_by_user_id])
    chunks: Mapped[list[UploadChunk]] = relationship(
        "UploadChunk",
        back_populates="batch",
        cascade="all, delete-orphan",
    )
    lab_records: Mapped[list[LabRecord]] = relationship(
        "LabRecord",
        back_populates="batch",
        cascade="all, delete-orphan",
    )
    validation_issues: Mapped[list[ValidationIssue]] = relationship(
        "ValidationIssue",
        back_populates="batch",
        cascade="all, delete-orphan",
    )
    ai_call_logs: Mapped[list[AICallLog]] = relationship("AICallLog", back_populates="batch")


class UploadChunk(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "upload_chunks"
    __table_args__ = (
        UniqueConstraint("batch_id", "chunk_index"),
        CheckConstraint("chunk_index >= 0", name="non_negative_chunk_index"),
        CheckConstraint("chunk_size_bytes > 0", name="positive_chunk_size"),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("upload_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    temp_storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    batch: Mapped[UploadBatch] = relationship("UploadBatch", back_populates="chunks")


class LabRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "lab_records"
    __table_args__ = (
        CheckConstraint(
            "result IS NULL OR result IN ('S', 'I', 'R')",
            name="valid_sir_result",
        ),
        CheckConstraint(
            "patient_setting IS NULL OR patient_setting IN ('inpatient', 'outpatient')",
            name="valid_patient_setting",
        ),
        Index(
            "ix_lab_records_dashboard_query",
            "is_approved_for_dashboard",
            "facility_id",
            "organism_code",
            "antibiotic_code",
            "specimen_date",
        ),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("upload_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    row_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    # Salted SHA-256 hash computed on server before PII redaction; never store raw lab numbers.
    lab_number_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    duplicate_fingerprint: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    specimen_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("specimens.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    specimen_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    specimen_raw: Mapped[str | None] = mapped_column(String(200), nullable=True)
    organism_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("organisms.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    organism_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    organism_raw: Mapped[str | None] = mapped_column(String(200), nullable=True)
    antibiotic_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("antibiotics.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    antibiotic_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    antibiotic_raw: Mapped[str | None] = mapped_column(String(200), nullable=True)
    result: Mapped[str | None] = mapped_column(String(8), nullable=True)
    specimen_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    age_group: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sex: Mapped[str | None] = mapped_column(String(16), nullable=True)
    patient_setting: Mapped[str | None] = mapped_column(String(16), nullable=True)
    field_confidences_json: Mapped[dict[str, float] | None] = mapped_column(JSONB, nullable=True)
    source_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_duplicate: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    # Strict HITL gate: stays False until a lab supervisor or backup approver approves the batch.
    is_approved_for_dashboard: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        index=True,
    )

    batch: Mapped[UploadBatch] = relationship("UploadBatch", back_populates="lab_records")
    facility: Mapped[Facility] = relationship("Facility", back_populates="lab_records")
    specimen: Mapped[Specimen | None] = relationship("Specimen")
    organism: Mapped[Organism | None] = relationship("Organism")
    antibiotic: Mapped[Antibiotic | None] = relationship("Antibiotic")
    edit_logs: Mapped[list[LabRecordEditLog]] = relationship(
        "LabRecordEditLog",
        back_populates="lab_record",
        cascade="all, delete-orphan",
    )
    validation_issues: Mapped[list[ValidationIssue]] = relationship(
        "ValidationIssue",
        back_populates="lab_record",
        cascade="all, delete-orphan",
    )


class LabRecordEditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "lab_record_edit_logs"

    lab_record_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lab_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    editor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    before_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    after_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    edit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    lab_record: Mapped[LabRecord] = relationship("LabRecord", back_populates="edit_logs")
    editor: Mapped[User] = relationship("User")


class ValidationIssue(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "validation_issues"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('error', 'warning')",
            name="valid_issue_severity",
        ),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("upload_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lab_record_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("lab_records.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    field_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="warning",
        server_default=text("'warning'"),
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        index=True,
    )
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    batch: Mapped[UploadBatch] = relationship("UploadBatch", back_populates="validation_issues")
    lab_record: Mapped[LabRecord | None] = relationship(
        "LabRecord",
        back_populates="validation_issues",
    )
    resolved_by: Mapped[User | None] = relationship("User")
