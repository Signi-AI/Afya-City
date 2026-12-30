import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import StorageDecryptionError, StoragePathError, read_encrypted_batch
from app.models.ingestion import UploadBatch
from app.services.audit import (
    AUDIT_ACTION_BATCH_PARSE_FAILED,
    AUDIT_ACTION_BATCH_SCRUBBED,
    record_audit_event,
)
from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload
from app.services.parsing import DocumentParseError, OCREngine, ParsedDocument, parse_document
from app.services.pii import (
    PII_CATEGORY_ORDER,
    SCRUB_REPORT_SCHEMA_VERSION,
    scrub_document,
)
from app.services.report_types import report_type_registry

logger = logging.getLogger(__name__)

IDEMPOTENT_PROCESSED_STATUSES = frozenset(
    {"scrubbed", "extracting", "needs_review", "approved", "rejected"}
)

_PARSE_ERROR_MESSAGES: dict[str, str] = {
    "corrupted_file": "Uploaded file could not be read or appears corrupted.",
    "empty_file": "Uploaded file contains no extractable text or data rows.",
    "file_limit_exceeded": "Uploaded file exceeds server parsing or OCR size limits.",
    "ocr_unavailable": "Local OCR engine is not available on the server.",
    "ocr_failed": "Local OCR engine failed while processing the uploaded file.",
    "ocr_timeout": "Local OCR processing timed out.",
    "ocr_required": "Local OCR is required for this file format.",
    "unsupported_format": "Unsupported file format.",
}

_EXTENSION_TO_PARSER: dict[str, str] = {
    ".csv": "csv",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".docx": "docx",
    ".pdf": "pdf_text",
    ".png": "image_ocr",
    ".jpg": "image_ocr",
    ".jpeg": "image_ocr",
}

_MIME_TO_PARSER: dict[str, str] = {
    "text/csv": "csv",
    "application/csv": "csv",
    "text/plain": "csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/pdf": "pdf_text",
    "image/png": "image_ocr",
    "image/jpeg": "image_ocr",
    "image/jpg": "image_ocr",
}

def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.perf_counter() - started) * 1000)))


def _infer_parser_name(filename: str, content_type: str | None) -> str | None:
    extension = Path(filename.strip()).suffix.lower()
    if extension:
        return _EXTENSION_TO_PARSER.get(extension)
    if content_type:
        normalized_mime = content_type.split(";", 1)[0].strip().lower()
        return _MIME_TO_PARSER.get(normalized_mime)
    return None


def _classify_processing_error(exc: Exception, *, stage: str) -> tuple[str, str]:
    if isinstance(exc, FileNotFoundError):
        return (
            "missing_encrypted_file",
            "Encrypted upload file could not be found in storage.",
        )
    if isinstance(exc, StoragePathError):
        return (
            "invalid_storage_path",
            "Upload storage path is invalid.",
        )
    if isinstance(exc, StorageDecryptionError):
        return (
            "decryption_failed",
            "Encrypted upload file could not be decrypted.",
        )
    if isinstance(exc, DocumentParseError):
        message = _PARSE_ERROR_MESSAGES.get(exc.error_code)
        if message is not None:
            return (exc.error_code, message)
        return ("parse_failed", "Document parsing failed.")
    if isinstance(exc, TextOnlyPayloadError):
        return (
            "text_only_guard_failed",
            "Extracted content failed text-only privacy validation.",
        )
    if isinstance(exc, ValueError):
        exc_text = str(exc)
        if "PII_HASH_SALT" in exc_text:
            return (
                "pii_config_error",
                "PII hashing configuration is invalid on the server.",
            )
        if stage == "parse":
            if "OCR_" in exc_text or "OCR " in exc_text:
                return (
                    "ocr_config_error",
                    "Local OCR configuration is invalid on the server.",
                )
            return ("parse_failed", "Document parsing failed.")
        if stage == "scrub":
            return (
                "pii_scrub_failed",
                "Failed to de-identify extracted report text.",
            )
        return (
            "processing_failed",
            "Unexpected error while processing uploaded report.",
        )
    if isinstance(exc, RuntimeError) and "FILE_ENCRYPTION_KEY" in str(exc):
        return (
            "decryption_failed",
            "File decryption configuration is invalid on the server.",
        )
    return (
        "processing_failed",
        "Unexpected error while processing uploaded report.",
    )


def _resolve_failed_parser(
    parsed: ParsedDocument | None,
    inferred_parser: str | None,
    error_code: str,
) -> str | None:
    if parsed is not None:
        return parsed.parser_used
    if inferred_parser == "pdf_text" and error_code.startswith("ocr_"):
        return "pdf_ocr"
    return inferred_parser


def _build_failure_scrub_report(
    *,
    error_code: str,
    error_message: str,
    parser_used: str | None,
    ocr_used: bool,
    ocr_engine: str | None,
    page_count: int,
    row_count: int,
    duration_ms: int,
) -> dict[str, Any]:
    return {
        "schema_version": SCRUB_REPORT_SCHEMA_VERSION,
        "parser_used": parser_used,
        "ocr_used": bool(ocr_used),
        "ocr_engine": ocr_engine,
        "page_count": int(page_count),
        "row_count": int(row_count),
        "char_count": 0,
        "redaction_counts": {category: 0 for category in PII_CATEGORY_ORDER},
        "total_redactions": 0,
        "lab_hashes_generated": 0,
        "duration_ms": max(0, int(duration_ms)),
        "completed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "error_code": error_code,
        "error_message": error_message,
    }


def _mark_batch_failed(
    db: Session,
    batch: UploadBatch,
    *,
    error_code: str,
    error_message: str,
    parser_used: str | None,
    ocr_used: bool = False,
    ocr_engine: str | None = None,
    page_count: int = 0,
    row_count: int = 0,
    duration_ms: int = 0,
) -> dict[str, str]:
    batch.upload_state = "failed"
    batch.scrubbed_text = None
    batch.scrub_report_json = _build_failure_scrub_report(
        error_code=error_code,
        error_message=error_message,
        parser_used=parser_used,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine,
        page_count=page_count,
        row_count=row_count,
        duration_ms=duration_ms,
    )
    record_audit_event(
        db,
        action=AUDIT_ACTION_BATCH_PARSE_FAILED,
        resource_type="upload_batch",
        actor_user_id=None,
        resource_id=batch.id,
        facility_id=batch.facility_id,
        metadata={
            "error_code": error_code,
            "parser_used": parser_used,
        },
        commit=False,
    )
    db.commit()
    return {"batch_id": str(batch.id), "status": "failed"}


def process_upload_batch(
    db: Session,
    batch_id: uuid.UUID,
    *,
    ocr_engine: OCREngine | None = None,
) -> dict[str, str]:
    batch = db.scalar(select(UploadBatch).where(UploadBatch.id == batch_id).with_for_update())
    if batch is None:
        return {"batch_id": str(batch_id), "status": "not_found"}

    if batch.upload_state != "completed":
        return {"batch_id": str(batch.id), "status": batch.upload_state}

    if batch.status in IDEMPOTENT_PROCESSED_STATUSES:
        return {"batch_id": str(batch.id), "status": batch.status}

    if batch.status == "parsing":
        return {"batch_id": str(batch.id), "status": "parsing"}

    started = time.perf_counter()
    filename = batch.original_filename
    content_type = batch.content_type
    encrypted_storage_path = batch.encrypted_storage_path
    inferred_parser = _infer_parser_name(filename, content_type)

    report_config = report_type_registry.get(batch.report_type)
    if report_config is None or not report_config.enabled:
        logger.warning(
            "Batch processing rejected batch_id=%s error_code=unsupported_report_type",
            batch_id,
        )
        return _mark_batch_failed(
            db,
            batch,
            error_code="unsupported_report_type",
            error_message="Batch report type is not enabled for ingestion.",
            parser_used=inferred_parser,
            duration_ms=_elapsed_ms(started),
        )

    if not encrypted_storage_path or batch.raw_deleted_at is not None:
        logger.warning(
            "Batch processing failed batch_id=%s error_code=missing_encrypted_file",
            batch_id,
        )
        return _mark_batch_failed(
            db,
            batch,
            error_code="missing_encrypted_file",
            error_message="Encrypted upload file is unavailable.",
            parser_used=inferred_parser,
            duration_ms=_elapsed_ms(started),
        )

    batch.status = "parsing"
    db.commit()

    parsed: ParsedDocument | None = None
    stage = "decrypt"
    try:
        # Decrypt raw upload strictly in memory; never write plaintext files to disk.
        raw_bytes = read_encrypted_batch(encrypted_storage_path)
        stage = "parse"
        parsed = parse_document(
            raw_bytes,
            filename=filename,
            content_type=content_type,
            ocr_engine=ocr_engine,
        )
        del raw_bytes
        stage = "scrub"
        scrub_result = scrub_document(parsed)
        stage = "guard"
        validated_text = assert_text_only_payload(scrub_result.scrubbed_text)
    except Exception as exc:
        error_code, error_message = _classify_processing_error(exc, stage=stage)
        failed_parser = _resolve_failed_parser(parsed, inferred_parser, error_code)
        # Never log exception messages or file contents; log only sanitized metadata.
        logger.warning(
            "Batch processing failed batch_id=%s error_code=%s parser_used=%s exc_type=%s",
            batch_id,
            error_code,
            failed_parser,
            type(exc).__name__,
        )
        db.rollback()
        failed_batch = db.scalar(
            select(UploadBatch).where(UploadBatch.id == batch_id).with_for_update()
        )
        if failed_batch is None:
            return {"batch_id": str(batch_id), "status": "not_found"}
        if failed_batch.upload_state != "completed":
            return {"batch_id": str(failed_batch.id), "status": failed_batch.upload_state}
        if failed_batch.status != "parsing":
            return {"batch_id": str(failed_batch.id), "status": failed_batch.status}
        return _mark_batch_failed(
            db,
            failed_batch,
            error_code=error_code,
            error_message=error_message,
            parser_used=failed_parser,
            ocr_used=(
                parsed.ocr_used
                if parsed is not None
                else error_code in {"ocr_failed", "ocr_timeout"}
            ),
            ocr_engine=parsed.ocr_engine if parsed is not None else None,
            page_count=parsed.page_count if parsed is not None else 0,
            row_count=parsed.row_count if parsed is not None else 0,
            duration_ms=_elapsed_ms(started),
        )

    total_duration_ms = _elapsed_ms(started)
    scrub_report = dict(scrub_result.scrub_report)
    scrub_report["duration_ms"] = total_duration_ms

    locked_batch = db.scalar(
        select(UploadBatch).where(UploadBatch.id == batch_id).with_for_update()
    )
    if locked_batch is None:
        return {"batch_id": str(batch_id), "status": "not_found"}
    if locked_batch.upload_state != "completed":
        return {"batch_id": str(locked_batch.id), "status": locked_batch.upload_state}
    if locked_batch.status != "parsing":
        return {"batch_id": str(locked_batch.id), "status": locked_batch.status}

    locked_batch.scrubbed_text = validated_text
    locked_batch.scrub_report_json = scrub_report
    locked_batch.status = "scrubbed"
    record_audit_event(
        db,
        action=AUDIT_ACTION_BATCH_SCRUBBED,
        resource_type="upload_batch",
        actor_user_id=None,
        resource_id=locked_batch.id,
        facility_id=locked_batch.facility_id,
        metadata={
            "parser_used": scrub_report["parser_used"],
            "ocr_used": scrub_report["ocr_used"],
            "total_redactions": scrub_report["total_redactions"],
            "lab_hashes_generated": scrub_report["lab_hashes_generated"],
            "duration_ms": total_duration_ms,
        },
        commit=False,
    )
    db.commit()
    return {"batch_id": str(locked_batch.id), "status": "scrubbed"}
