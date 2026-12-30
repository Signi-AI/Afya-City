import hashlib
import hmac
import logging
import math
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import Select, and_, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import ensure_facility_access
from app.core.storage import (
    cleanup_temp_chunks,
    delete_encrypted_batch,
    read_temp_chunk,
    resolve_storage_path,
    write_encrypted_batch,
    write_temp_chunk,
)
from app.models.auth import FacilityBackupApprover, User
from app.models.facility import Facility
from app.models.ingestion import UploadBatch, UploadChunk
from app.schemas.pagination import PaginatedResponse, PaginationParams, compute_total_pages
from app.schemas.uploads import (
    BatchStatus,
    ScrubRedactionCounts,
    ScrubReportResponse,
    ScrubSummaryResponse,
    UploadBatchDetailResponse,
    UploadBatchResponse,
    UploadChunkResponse,
    UploadCompleteRequest,
    UploadInitRequest,
    UploadInitResponse,
    UploadState,
)
from app.services.audit import (
    AUDIT_ACTION_BATCH_REPROCESS_REQUESTED,
    AUDIT_ACTION_UPLOAD_ABORTED,
    AUDIT_ACTION_UPLOAD_COMPLETED,
    AUDIT_ACTION_UPLOAD_INIT,
    record_audit_event,
)
from app.services.report_types import report_type_registry
from app.worker.tasks import process_batch

logger = logging.getLogger(__name__)
MAX_UPLOAD_CHUNKS = 1024
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

ALLOWED_MIME_TYPES_BY_EXTENSION: dict[str, frozenset[str]] = {
    ".csv": frozenset({"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"}),
    ".xlsx": frozenset({"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
    ".xls": frozenset({"application/vnd.ms-excel"}),
    ".docx": frozenset({"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    ".pdf": frozenset({"application/pdf"}),
    ".png": frozenset({"image/png"}),
    ".jpg": frozenset({"image/jpeg", "image/jpg"}),
    ".jpeg": frozenset({"image/jpeg", "image/jpg"}),
}

UPLOAD_BATCH_SORT_COLUMNS = {
    "created_at": UploadBatch.created_at,
    "updated_at": UploadBatch.updated_at,
    "original_filename": UploadBatch.original_filename,
    "file_size_bytes": UploadBatch.file_size_bytes,
    "upload_state": UploadBatch.upload_state,
    "status": UploadBatch.status,
    "reporting_week_start": UploadBatch.reporting_week_start,
}


def _escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sanitize_original_filename(raw_filename: str) -> str:
    if _CONTROL_CHARS_RE.search(raw_filename):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename contains invalid control characters.",
        )
    basename = re.split(r"[/\\]+", raw_filename.strip())[-1].strip()
    basename = re.sub(r"\.{2,}", ".", basename).lstrip(". ").strip()
    if not basename or basename in {".", ".."} or len(basename) > 255:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")
    return basename


def _normalize_mime_type(raw_content_type: str) -> str:
    return raw_content_type.split(";", 1)[0].strip().lower()


def _validate_file_type(filename: str, content_type: str) -> str:
    extension = Path(filename).suffix.lower()
    allowed_mimes = ALLOWED_MIME_TYPES_BY_EXTENSION.get(extension)
    if allowed_mimes is None:
        allowed = ", ".join(sorted(ALLOWED_MIME_TYPES_BY_EXTENSION))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{extension or '(none)'}' is not allowed. Allowed: {allowed}.",
        )
    normalized_mime = _normalize_mime_type(content_type)
    if normalized_mime not in allowed_mimes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"MIME type '{normalized_mime}' is not allowed for '{extension}' files.",
        )
    return normalized_mime


def _normalize_sha256(raw_digest: str, label: str) -> str:
    normalized = raw_digest.strip().lower()
    if not _SHA256_HEX_RE.match(normalized):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} SHA-256 digest format.",
        )
    return normalized


def _get_batch_for_write(
    db: Session, batch_id: uuid.UUID, current_user: User, *, for_update: bool = False
) -> UploadBatch:
    stmt = select(UploadBatch).where(UploadBatch.id == batch_id)
    if for_update:
        stmt = stmt.with_for_update()
    batch = db.scalar(stmt)
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload batch not found.")
    # Chunk upload writes are restricted strictly to the uploader's own facility.
    ensure_facility_access(current_user, batch.facility_id, allow_backup_approver=False)
    return batch


def _as_optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return None


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    return default


def _as_non_negative_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if value >= 0 else default
    return default


def _build_scrub_summary(raw_report: dict[str, Any] | None) -> ScrubSummaryResponse | None:
    if not isinstance(raw_report, dict) or not raw_report:
        return None
    return ScrubSummaryResponse(
        parser_used=_as_optional_str(raw_report.get("parser_used")),
        ocr_used=_as_bool(raw_report.get("ocr_used"), False),
        total_redactions=_as_non_negative_int(raw_report.get("total_redactions"), 0),
        error_code=_as_optional_str(raw_report.get("error_code")),
    )


def _build_scrub_report(raw_report: dict[str, Any] | None) -> ScrubReportResponse | None:
    if not isinstance(raw_report, dict) or not raw_report:
        return None
    raw_counts = raw_report.get("redaction_counts")
    counts_dict = raw_counts if isinstance(raw_counts, dict) else {}
    redaction_counts = ScrubRedactionCounts(
        person=_as_non_negative_int(counts_dict.get("person"), 0),
        phone=_as_non_negative_int(counts_dict.get("phone"), 0),
        lab_number=_as_non_negative_int(counts_dict.get("lab_number"), 0),
        email=_as_non_negative_int(counts_dict.get("email"), 0),
        id_number=_as_non_negative_int(counts_dict.get("id_number"), 0),
        address=_as_non_negative_int(counts_dict.get("address"), 0),
    )
    return ScrubReportResponse(
        schema_version=_as_optional_str(raw_report.get("schema_version")) or "1.0",
        parser_used=_as_optional_str(raw_report.get("parser_used")),
        ocr_used=_as_bool(raw_report.get("ocr_used"), False),
        ocr_engine=_as_optional_str(raw_report.get("ocr_engine")),
        page_count=_as_non_negative_int(raw_report.get("page_count"), 0),
        row_count=_as_non_negative_int(raw_report.get("row_count"), 0),
        char_count=_as_non_negative_int(raw_report.get("char_count"), 0),
        redaction_counts=redaction_counts,
        total_redactions=_as_non_negative_int(raw_report.get("total_redactions"), 0),
        lab_hashes_generated=_as_non_negative_int(raw_report.get("lab_hashes_generated"), 0),
        duration_ms=_as_non_negative_int(raw_report.get("duration_ms"), 0),
        completed_at=_as_optional_str(raw_report.get("completed_at")),
        error_code=_as_optional_str(raw_report.get("error_code")),
        error_message=_as_optional_str(raw_report.get("error_message")),
    )


def _count_received_chunks(db: Session, batch_id: uuid.UUID) -> int:
    return int(
        db.scalar(select(func.count(UploadChunk.id)).where(UploadChunk.batch_id == batch_id)) or 0
    )


def _build_batch_response(batch: UploadBatch, received_chunks: int) -> UploadBatchResponse:
    return UploadBatchResponse(
        id=batch.id,
        facility_id=batch.facility_id,
        uploaded_by_user_id=batch.uploaded_by_user_id,
        report_type=batch.report_type,
        original_filename=batch.original_filename,
        content_type=batch.content_type,
        file_size_bytes=batch.file_size_bytes,
        file_sha256=batch.file_sha256,
        total_chunks=batch.total_chunks,
        received_chunks=received_chunks,
        upload_state=batch.upload_state,  # type: ignore[arg-type]
        status=batch.status,  # type: ignore[arg-type]
        reporting_week_start=batch.reporting_week_start,
        scrub_summary=_build_scrub_summary(batch.scrub_report_json),
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


def _build_batch_detail_response(
    batch: UploadBatch, received_chunks: int
) -> UploadBatchDetailResponse:
    return UploadBatchDetailResponse(
        id=batch.id,
        facility_id=batch.facility_id,
        uploaded_by_user_id=batch.uploaded_by_user_id,
        report_type=batch.report_type,
        original_filename=batch.original_filename,
        content_type=batch.content_type,
        file_size_bytes=batch.file_size_bytes,
        file_sha256=batch.file_sha256,
        total_chunks=batch.total_chunks,
        received_chunks=received_chunks,
        upload_state=batch.upload_state,  # type: ignore[arg-type]
        status=batch.status,  # type: ignore[arg-type]
        reporting_week_start=batch.reporting_week_start,
        scrub_summary=_build_scrub_summary(batch.scrub_report_json),
        scrub_report_json=_build_scrub_report(batch.scrub_report_json),
        created_at=batch.created_at,
        updated_at=batch.updated_at,
    )


def init_upload(
    db: Session,
    payload: UploadInitRequest,
    *,
    current_user: User,
    ip_address: str | None = None,
) -> UploadInitResponse:
    target_facility_id = payload.facility_id or current_user.facility_id
    if target_facility_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must be assigned to a facility to upload reports.",
        )
    ensure_facility_access(current_user, target_facility_id, allow_backup_approver=False)

    facility = db.scalar(select(Facility).where(Facility.id == target_facility_id))
    if facility is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found.")
    if not facility.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploads are not permitted for an inactive facility.",
        )

    normalized_report_type = payload.report_type.strip().lower()
    report_config = report_type_registry.get(normalized_report_type)
    if report_config is None or not report_config.enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Report type '{normalized_report_type}' is not enabled.",
        )

    sanitized_filename = sanitize_original_filename(payload.original_filename)
    normalized_mime = _validate_file_type(sanitized_filename, payload.content_type)

    settings = get_settings()
    if payload.file_size_bytes > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"file_size_bytes exceeds maximum allowed {settings.max_upload_bytes}.",
        )

    max_chunk_size = min(settings.upload_chunk_size_bytes, settings.max_upload_bytes)
    if payload.chunk_size_bytes is not None and payload.chunk_size_bytes > max_chunk_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"chunk_size_bytes exceeds maximum allowed {max_chunk_size}.",
        )
    effective_chunk_size = payload.chunk_size_bytes or max_chunk_size

    total_chunks = math.ceil(payload.file_size_bytes / effective_chunk_size)
    if total_chunks > MAX_UPLOAD_CHUNKS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Upload requires {total_chunks} chunks, exceeding limit {MAX_UPLOAD_CHUNKS}.",
        )

    batch = UploadBatch(
        facility_id=target_facility_id,
        uploaded_by_user_id=current_user.id,
        report_type=report_config.key,
        original_filename=sanitized_filename,
        content_type=normalized_mime,
        file_size_bytes=payload.file_size_bytes,
        total_chunks=total_chunks,
        upload_state="uploading",
        status="uploaded",
        reporting_week_start=payload.reporting_week_start,
    )
    db.add(batch)
    db.flush()
    record_audit_event(
        db,
        action=AUDIT_ACTION_UPLOAD_INIT,
        resource_type="upload_batch",
        actor_user_id=current_user.id,
        resource_id=batch.id,
        facility_id=batch.facility_id,
        ip_address=ip_address,
        metadata={
            "report_type": batch.report_type,
            "content_type": batch.content_type,
            "file_size_bytes": batch.file_size_bytes,
            "total_chunks": batch.total_chunks,
            "upload_state": batch.upload_state,
        },
        commit=False,
    )
    db.commit()
    db.refresh(batch)

    return UploadInitResponse(
        batch_id=batch.id,
        facility_id=batch.facility_id,
        report_type=batch.report_type,
        original_filename=batch.original_filename,
        content_type=batch.content_type,
        file_size_bytes=batch.file_size_bytes,
        chunk_size_bytes=effective_chunk_size,
        total_chunks=batch.total_chunks,
        upload_state=batch.upload_state,  # type: ignore[arg-type]
        status=batch.status,  # type: ignore[arg-type]
        created_at=batch.created_at,
    )


def upload_chunk(
    db: Session,
    batch_id: uuid.UUID,
    chunk_index: int,
    *,
    chunk: UploadFile,
    chunk_sha256: str,
    current_user: User,
) -> UploadChunkResponse:
    batch = _get_batch_for_write(db, batch_id, current_user, for_update=True)
    if batch.upload_state != "uploading":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot upload chunks for batch in '{batch.upload_state}' state.",
        )
    if chunk_index < 0 or chunk_index >= batch.total_chunks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"chunk_index must be between 0 and {batch.total_chunks - 1}.",
        )

    expected_sha256 = _normalize_sha256(chunk_sha256, "chunk")
    settings = get_settings()
    chunk_bytes = chunk.file.read(settings.upload_chunk_size_bytes + 1)
    if not chunk_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Chunk payload cannot be empty."
        )
    if len(chunk_bytes) > settings.upload_chunk_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Chunk size exceeds maximum allowed {settings.upload_chunk_size_bytes}.",
        )
    if len(chunk_bytes) > batch.file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chunk size exceeds declared file_size_bytes.",
        )

    actual_sha256 = hashlib.sha256(chunk_bytes).hexdigest()
    if not hmac.compare_digest(actual_sha256, expected_sha256):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chunk SHA-256 checksum mismatch.",
        )

    other_chunks_bytes = int(
        db.scalar(
            select(func.coalesce(func.sum(UploadChunk.chunk_size_bytes), 0)).where(
                UploadChunk.batch_id == batch.id, UploadChunk.chunk_index != chunk_index
            )
        )
        or 0
    )
    if other_chunks_bytes + len(chunk_bytes) > batch.file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cumulative chunk size exceeds declared file_size_bytes.",
        )

    existing = db.scalar(
        select(UploadChunk).where(
            UploadChunk.batch_id == batch.id, UploadChunk.chunk_index == chunk_index
        )
    )
    temp_relpath = write_temp_chunk(batch.id, chunk_index, chunk_bytes)
    now = datetime.now(UTC)

    if existing is not None:
        existing.chunk_size_bytes = len(chunk_bytes)
        existing.chunk_sha256 = actual_sha256
        existing.temp_storage_path = temp_relpath
        existing.received_at = now
        chunk_row = existing
    else:
        chunk_row = UploadChunk(
            batch_id=batch.id,
            chunk_index=chunk_index,
            chunk_size_bytes=len(chunk_bytes),
            chunk_sha256=actual_sha256,
            temp_storage_path=temp_relpath,
            received_at=now,
        )
        db.add(chunk_row)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(UploadChunk).where(
                UploadChunk.batch_id == batch.id, UploadChunk.chunk_index == chunk_index
            )
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Concurrent chunk write conflict."
            )
        existing.chunk_size_bytes = len(chunk_bytes)
        existing.chunk_sha256 = actual_sha256
        existing.temp_storage_path = temp_relpath
        existing.received_at = now
        db.commit()
        chunk_row = existing
    except Exception:
        db.rollback()
        if existing is None:
            resolve_storage_path(temp_relpath).unlink(missing_ok=True)
        raise

    db.refresh(chunk_row)
    received_chunks = int(
        db.scalar(select(func.count(UploadChunk.id)).where(UploadChunk.batch_id == batch.id)) or 0
    )

    return UploadChunkResponse(
        batch_id=batch.id,
        chunk_index=chunk_row.chunk_index,
        chunk_size_bytes=chunk_row.chunk_size_bytes,
        chunk_sha256=chunk_row.chunk_sha256,
        received_chunks=received_chunks,
        total_chunks=batch.total_chunks,
        received_at=chunk_row.received_at,
    )


def complete_upload(
    db: Session,
    batch_id: uuid.UUID,
    payload: UploadCompleteRequest,
    *,
    current_user: User,
    ip_address: str | None = None,
) -> UploadBatchResponse:
    batch = _get_batch_for_write(db, batch_id, current_user, for_update=True)
    if batch.upload_state != "uploading":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot complete batch in '{batch.upload_state}' state.",
        )

    expected_file_sha256 = _normalize_sha256(payload.file_sha256, "file")
    chunks = list(
        db.scalars(
            select(UploadChunk)
            .where(UploadChunk.batch_id == batch.id)
            .order_by(UploadChunk.chunk_index.asc())
        ).all()
    )

    present_indices = {chunk.chunk_index for chunk in chunks}
    missing_indices = [idx for idx in range(batch.total_chunks) if idx not in present_indices]
    if missing_indices:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing upload chunks: {missing_indices}.",
        )

    settings = get_settings()
    declared_sum = sum(chunk.chunk_size_bytes for chunk in chunks)
    if declared_sum != batch.file_size_bytes or declared_sum > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assembled chunk size does not match declared file_size_bytes.",
        )

    assembled = bytearray()
    full_hasher = hashlib.sha256()
    for chunk in chunks:
        try:
            chunk_bytes = read_temp_chunk(batch.id, chunk.chunk_index)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Temporary chunk file {chunk.chunk_index} is missing.",
            ) from exc

        actual_chunk_sha256 = hashlib.sha256(chunk_bytes).hexdigest()
        if not hmac.compare_digest(actual_chunk_sha256, chunk.chunk_sha256):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stored chunk {chunk.chunk_index} failed integrity verification.",
            )
        assembled.extend(chunk_bytes)
        full_hasher.update(chunk_bytes)
        if len(assembled) > batch.file_size_bytes or len(assembled) > settings.max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Assembled file exceeds declared file_size_bytes.",
            )

    if len(assembled) != batch.file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assembled file size does not match declared file_size_bytes.",
        )
    if not hmac.compare_digest(full_hasher.hexdigest(), expected_file_sha256):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full file SHA-256 checksum mismatch.",
        )

    encrypted_relpath = write_encrypted_batch(batch.facility_id, batch.id, bytes(assembled))
    batch.file_sha256 = expected_file_sha256
    batch.encrypted_storage_path = encrypted_relpath
    batch.upload_state = "completed"
    batch.status = "uploaded"
    for chunk in chunks:
        chunk.temp_storage_path = None

    try:
        record_audit_event(
            db,
            action=AUDIT_ACTION_UPLOAD_COMPLETED,
            resource_type="upload_batch",
            actor_user_id=current_user.id,
            resource_id=batch.id,
            facility_id=batch.facility_id,
            ip_address=ip_address,
            metadata={
                "report_type": batch.report_type,
                "content_type": batch.content_type,
                "file_size_bytes": batch.file_size_bytes,
                "total_chunks": batch.total_chunks,
                "file_sha256": expected_file_sha256,
                "upload_state": batch.upload_state,
                "status": batch.status,
            },
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        delete_encrypted_batch(encrypted_relpath)
        raise

    cleanup_temp_chunks(batch.id)
    # Pass only batch_id to Redis/Celery; never transmit file bytes, OCR text, or PII.
    try:
        process_batch.delay(str(batch.id))
    except Exception as exc:
        logger.error(
            "Failed to enqueue uploads.process_batch for batch_id=%s exc_type=%s",
            batch.id,
            type(exc).__name__,
        )
    db.refresh(batch)

    return _build_batch_response(batch, received_chunks=len(chunks))


def abort_upload(
    db: Session,
    batch_id: uuid.UUID,
    *,
    current_user: User,
    ip_address: str | None = None,
) -> UploadBatchResponse:
    batch = _get_batch_for_write(db, batch_id, current_user, for_update=True)
    if batch.upload_state != "uploading":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot abort batch in '{batch.upload_state}' state.",
        )

    chunks = list(db.scalars(select(UploadChunk).where(UploadChunk.batch_id == batch.id)).all())
    for chunk in chunks:
        chunk.temp_storage_path = None
    batch.upload_state = "aborted"

    record_audit_event(
        db,
        action=AUDIT_ACTION_UPLOAD_ABORTED,
        resource_type="upload_batch",
        actor_user_id=current_user.id,
        resource_id=batch.id,
        facility_id=batch.facility_id,
        ip_address=ip_address,
        metadata={"report_type": batch.report_type, "upload_state": batch.upload_state},
        commit=False,
    )
    db.commit()
    cleanup_temp_chunks(batch.id)
    db.refresh(batch)

    return _build_batch_response(batch, received_chunks=len(chunks))


def _active_backup_approver_clauses(now: datetime) -> tuple[Any, ...]:
    return (
        FacilityBackupApprover.is_active.is_(True),
        or_(FacilityBackupApprover.starts_at.is_(None), FacilityBackupApprover.starts_at <= now),
        or_(FacilityBackupApprover.ends_at.is_(None), FacilityBackupApprover.ends_at >= now),
    )


def _apply_batch_scope(
    stmt: Select[tuple[UploadBatch]], current_user: User
) -> Select[tuple[UploadBatch]]:
    if not current_user.role.is_facility_scoped:
        return stmt

    if current_user.role.key == "lab_supervisor":
        now = datetime.now(UTC)
        backup_facility_ids = select(FacilityBackupApprover.facility_id).where(
            FacilityBackupApprover.user_id == current_user.id,
            *_active_backup_approver_clauses(now),
        )
        if current_user.facility_id is not None:
            return stmt.where(
                or_(
                    UploadBatch.facility_id == current_user.facility_id,
                    UploadBatch.facility_id.in_(backup_facility_ids),
                )
            )
        return stmt.where(UploadBatch.facility_id.in_(backup_facility_ids))

    if current_user.facility_id is not None:
        return stmt.where(UploadBatch.facility_id == current_user.facility_id)
    return stmt.where(false())


def _compute_batch_counts(
    db: Session, scoped_stmt: Select[tuple[UploadBatch]]
) -> dict[str, int]:
    scoped = scoped_stmt.subquery()
    completed = scoped.c.upload_state == "completed"
    row = db.execute(
        select(
            func.count(scoped.c.id),
            func.count(scoped.c.id).filter(scoped.c.upload_state == "uploading"),
            func.count(scoped.c.id).filter(scoped.c.upload_state == "aborted"),
            func.count(scoped.c.id).filter(scoped.c.upload_state == "failed"),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "uploaded")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "parsing")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "scrubbed")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "extracting")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "needs_review")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "approved")),
            func.count(scoped.c.id).filter(and_(completed, scoped.c.status == "rejected")),
        )
    ).one()
    return {
        "all": int(row[0] or 0),
        "uploading": int(row[1] or 0),
        "aborted": int(row[2] or 0),
        "failed": int(row[3] or 0),
        "uploaded": int(row[4] or 0),
        "parsing": int(row[5] or 0),
        "scrubbed": int(row[6] or 0),
        "extracting": int(row[7] or 0),
        "needs_review": int(row[8] or 0),
        "approved": int(row[9] or 0),
        "rejected": int(row[10] or 0),
    }


def list_upload_batches(
    db: Session,
    pagination: PaginationParams,
    *,
    current_user: User,
    facility_id: uuid.UUID | None = None,
    upload_state: UploadState | None = None,
    batch_status: BatchStatus | None = None,
    report_type: str | None = None,
) -> PaginatedResponse[UploadBatchResponse]:
    sort_column = UPLOAD_BATCH_SORT_COLUMNS.get(pagination.sort_by)
    if sort_column is None:
        allowed = ", ".join(sorted(UPLOAD_BATCH_SORT_COLUMNS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by '{pagination.sort_by}'. Allowed values: {allowed}.",
        )

    if facility_id is not None:
        ensure_facility_access(
            current_user,
            facility_id,
            db=db,
            allow_backup_approver=(current_user.role.key == "lab_supervisor"),
        )

    scoped_stmt = _apply_batch_scope(select(UploadBatch), current_user)
    counts = _compute_batch_counts(db, scoped_stmt)

    filtered_stmt = scoped_stmt
    if facility_id is not None:
        filtered_stmt = filtered_stmt.where(UploadBatch.facility_id == facility_id)
    if upload_state is not None:
        filtered_stmt = filtered_stmt.where(UploadBatch.upload_state == upload_state)
    if batch_status is not None:
        if upload_state is None:
            filtered_stmt = filtered_stmt.where(UploadBatch.upload_state == "completed")
        filtered_stmt = filtered_stmt.where(UploadBatch.status == batch_status)
    if report_type and report_type.strip():
        filtered_stmt = filtered_stmt.where(
            UploadBatch.report_type == report_type.strip().lower()
        )
    if pagination.search:
        escaped = f"%{_escape_like_pattern(pagination.search)}%"
        filtered_stmt = filtered_stmt.where(
            or_(
                UploadBatch.original_filename.ilike(escaped, escape="\\"),
                UploadBatch.report_type.ilike(escaped, escape="\\"),
                UploadBatch.content_type.ilike(escaped, escape="\\"),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(filtered_stmt.subquery())) or 0)
    if pagination.order == "asc":
        order_clauses = (sort_column.asc(), UploadBatch.id.asc())
    else:
        order_clauses = (sort_column.desc(), UploadBatch.id.desc())

    batches = list(
        db.scalars(
            filtered_stmt.order_by(*order_clauses).offset(pagination.offset).limit(pagination.limit)
        ).all()
    )

    chunk_counts: dict[uuid.UUID, int] = {}
    if batches:
        rows = db.execute(
            select(UploadChunk.batch_id, func.count(UploadChunk.id))
            .where(UploadChunk.batch_id.in_([batch.id for batch in batches]))
            .group_by(UploadChunk.batch_id)
        ).all()
        chunk_counts = {row[0]: int(row[1]) for row in rows}

    return PaginatedResponse[UploadBatchResponse](
        items=[_build_batch_response(batch, chunk_counts.get(batch.id, 0)) for batch in batches],
        total=total,
        total_pages=compute_total_pages(total, pagination.limit),
        page=pagination.page,
        limit=pagination.limit,
        counts=counts,
    )


def get_upload_batch_detail(
    db: Session,
    batch_id: uuid.UUID,
    *,
    current_user: User,
) -> UploadBatchDetailResponse:
    batch = db.scalar(select(UploadBatch).where(UploadBatch.id == batch_id))
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload batch not found.")

    ensure_facility_access(
        current_user,
        batch.facility_id,
        db=db,
        allow_backup_approver=(current_user.role.key == "lab_supervisor"),
    )
    received_chunks = _count_received_chunks(db, batch.id)
    return _build_batch_detail_response(batch, received_chunks=received_chunks)


def reprocess_upload_batch(
    db: Session,
    batch_id: uuid.UUID,
    *,
    current_user: User,
    ip_address: str | None = None,
) -> UploadBatchResponse:
    batch = _get_batch_for_write(db, batch_id, current_user, for_update=True)
    can_reprocess = batch.upload_state == "failed" or (
        batch.upload_state == "completed" and batch.status == "uploaded"
    )
    if not can_reprocess:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot reprocess batch in upload_state='{batch.upload_state}' "
                f"and status='{batch.status}'."
            ),
        )
    if not batch.encrypted_storage_path or batch.raw_deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reprocess batch without an encrypted uploaded file.",
        )

    report_config = report_type_registry.get(batch.report_type)
    if report_config is None or not report_config.enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Report type '{batch.report_type}' is not enabled.",
        )

    previous_upload_state = batch.upload_state
    previous_status = batch.status
    batch.upload_state = "completed"
    batch.status = "uploaded"
    batch.scrubbed_text = None
    batch.scrub_report_json = None

    record_audit_event(
        db,
        action=AUDIT_ACTION_BATCH_REPROCESS_REQUESTED,
        resource_type="upload_batch",
        actor_user_id=current_user.id,
        resource_id=batch.id,
        facility_id=batch.facility_id,
        ip_address=ip_address,
        metadata={
            "previous_upload_state": previous_upload_state,
            "previous_status": previous_status,
        },
        commit=False,
    )
    db.commit()

    # Pass only batch_id to Redis/Celery; never transmit file bytes, OCR text, or PII.
    try:
        process_batch.delay(str(batch.id))
    except Exception as exc:
        logger.error(
            "Failed to enqueue uploads.process_batch for batch_id=%s exc_type=%s",
            batch.id,
            type(exc).__name__,
        )
    db.refresh(batch)

    received_chunks = _count_received_chunks(db, batch.id)
    return _build_batch_response(batch, received_chunks=received_chunks)
