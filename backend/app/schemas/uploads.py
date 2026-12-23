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
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
