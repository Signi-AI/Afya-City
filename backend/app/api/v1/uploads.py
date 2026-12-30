import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rate_limit import extract_client_ip
from app.core.rbac import RoleChecker
from app.models.auth import User
from app.schemas.pagination import PaginatedResponse, PaginationParams
from app.schemas.uploads import (
    BatchStatus,
    UploadBatchDetailResponse,
    UploadBatchResponse,
    UploadChunkResponse,
    UploadCompleteRequest,
    UploadInitRequest,
    UploadInitResponse,
    UploadState,
)
from app.services.uploads import (
    abort_upload,
    complete_upload,
    get_upload_batch_detail,
    init_upload,
    list_upload_batches,
    reprocess_upload_batch,
    upload_chunk,
)

UPLOAD_WRITER_ROLES = ("lab_tech", "lab_supervisor")
UPLOAD_BATCH_READER_ROLES = (
    "lab_tech",
    "lab_supervisor",
    "facility_manager",
    "cmoh",
    "city_health_staff",
    "admin",
    "evaluator",
)

router = APIRouter(prefix="/uploads", tags=["uploads"])
require_upload_writer = RoleChecker(UPLOAD_WRITER_ROLES)
require_batch_reader = RoleChecker(UPLOAD_BATCH_READER_ROLES)


@router.post("/init", response_model=UploadInitResponse, status_code=status.HTTP_201_CREATED)
def init_upload_endpoint(
    payload: UploadInitRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_upload_writer)],
) -> UploadInitResponse:
    return init_upload(
        db, payload, current_user=current_user, ip_address=extract_client_ip(request)
    )


@router.put("/{batch_id}/chunks/{chunk_index}", response_model=UploadChunkResponse)
def upload_chunk_endpoint(
    batch_id: uuid.UUID,
    chunk_index: Annotated[int, Path(ge=0)],
    chunk: Annotated[UploadFile, File()],
    chunk_sha256: Annotated[str, Form()],
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_upload_writer)],
) -> UploadChunkResponse:
    return upload_chunk(
        db,
        batch_id,
        chunk_index,
        chunk=chunk,
        chunk_sha256=chunk_sha256,
        current_user=current_user,
    )


@router.post("/{batch_id}/complete", response_model=UploadBatchResponse)
def complete_upload_endpoint(
    batch_id: uuid.UUID,
    payload: UploadCompleteRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_upload_writer)],
) -> UploadBatchResponse:
    return complete_upload(
        db, batch_id, payload, current_user=current_user, ip_address=extract_client_ip(request)
    )


@router.post("/{batch_id}/abort", response_model=UploadBatchResponse)
def abort_upload_endpoint(
    batch_id: uuid.UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_upload_writer)],
) -> UploadBatchResponse:
    return abort_upload(
        db, batch_id, current_user=current_user, ip_address=extract_client_ip(request)
    )


@router.get("/batches", response_model=PaginatedResponse[UploadBatchResponse])
def list_upload_batches_endpoint(
    pagination: Annotated[PaginationParams, Depends()],
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_batch_reader)],
    facility_id: Annotated[uuid.UUID | None, Query()] = None,
    upload_state: Annotated[UploadState | None, Query()] = None,
    batch_status: Annotated[BatchStatus | None, Query(alias="status")] = None,
    report_type: Annotated[str | None, Query()] = None,
) -> PaginatedResponse[UploadBatchResponse]:
    return list_upload_batches(
        db,
        pagination,
        current_user=current_user,
        facility_id=facility_id,
        upload_state=upload_state,
        batch_status=batch_status,
        report_type=report_type,
    )


@router.get("/batches/{batch_id}", response_model=UploadBatchDetailResponse)
def get_upload_batch_detail_endpoint(
    batch_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_batch_reader)],
) -> UploadBatchDetailResponse:
    return get_upload_batch_detail(db, batch_id, current_user=current_user)


@router.post(
    "/batches/{batch_id}/reprocess",
    response_model=UploadBatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def reprocess_upload_batch_endpoint(
    batch_id: uuid.UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(require_upload_writer)],
) -> UploadBatchResponse:
    return reprocess_upload_batch(
        db,
        batch_id,
        current_user=current_user,
        ip_address=extract_client_ip(request),
    )
