import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

UploadState = Literal["uploading", "completed", "failed", "aborted"]
BatchStatus = Literal[
    "uploaded", "parsing", "scrubbed", "extracting", "needs_review", "approved", "rejected"
]


class UploadInitRequest(BaseModel):
    original_filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=120)
    file_size_bytes: int = Field(ge=1)
    report_type: str = Field(default="amr_culture", min_length=1, max_length=50)
    reporting_week_start: date | None = None
    chunk_size_bytes: int | None = Field(default=None, ge=1)
    facility_id: uuid.UUID | None = None


class UploadInitResponse(BaseModel):
    batch_id: uuid.UUID
    facility_id: uuid.UUID
    report_type: str
    original_filename: str
    content_type: str
    file_size_bytes: int
    chunk_size_bytes: int
    total_chunks: int
    upload_state: UploadState
    status: BatchStatus
    created_at: datetime


class UploadChunkResponse(BaseModel):
    batch_id: uuid.UUID
    chunk_index: int
    chunk_size_bytes: int
    chunk_sha256: str
    received_chunks: int
    total_chunks: int
    received_at: datetime


class UploadCompleteRequest(BaseModel):
    file_sha256: str = Field(min_length=1, max_length=128)


class ScrubRedactionCounts(BaseModel):
    person: int = 0
    phone: int = 0
    lab_number: int = 0
    email: int = 0
    id_number: int = 0
    address: int = 0


class ScrubSummaryResponse(BaseModel):
    parser_used: str | None = None
    ocr_used: bool = False
    total_redactions: int = 0
    error_code: str | None = None


class ScrubReportResponse(BaseModel):
    schema_version: str = "1.0"
    parser_used: str | None = None
    ocr_used: bool = False
    ocr_engine: str | None = None
    page_count: int = 0
    row_count: int = 0
    char_count: int = 0
    redaction_counts: ScrubRedactionCounts = Field(default_factory=ScrubRedactionCounts)
    total_redactions: int = 0
    lab_hashes_generated: int = 0
    duration_ms: int = 0
    completed_at: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class UploadBatchResponse(BaseModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    uploaded_by_user_id: uuid.UUID
    report_type: str
    original_filename: str
    content_type: str
    file_size_bytes: int
    file_sha256: str | None = None
    total_chunks: int
    received_chunks: int
    upload_state: UploadState
    status: BatchStatus
    reporting_week_start: date | None = None
    scrub_summary: ScrubSummaryResponse | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UploadBatchDetailResponse(UploadBatchResponse):
    scrub_report_json: ScrubReportResponse | None = None
