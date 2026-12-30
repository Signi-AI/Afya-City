import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal, engine, get_db
from app.core.security import create_access_token, hash_password
from app.core.storage import (
    delete_encrypted_batch,
    get_storage_root,
    resolve_storage_path,
    write_encrypted_batch,
)
from app.main import app
from app.models.auth import FacilityBackupApprover, Role, User
from app.models.facility import Facility
from app.models.governance import AuditLog
from app.models.ingestion import UploadBatch
from app.services import ingestion_pipeline
from app.services import uploads as uploads_service
from app.services.audit import (
    AUDIT_ACTION_BATCH_PARSE_FAILED,
    AUDIT_ACTION_BATCH_REPROCESS_REQUESTED,
    AUDIT_ACTION_BATCH_SCRUBBED,
    sanitize_audit_metadata,
)
from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload
from app.services.parsing import DocumentParseError
from app.services.parsing import parse_document as real_parse_document
from app.services.pii import LAB_HASH_TOKEN_RE, REDACTED_PERSON_TOKEN, REDACTED_PHONE_TOKEN
from app.worker.tasks import process_batch
from scripts.seed_roles import seed_roles


def _resolve_synthetic_reports_dir() -> Path:
    backend_dir = Path(__file__).resolve().parents[1]
    for candidate in (
        backend_dir / "fixtures" / "synthetic" / "reports",
        backend_dir.parent / "fixtures" / "synthetic" / "reports",
    ):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("Could not locate fixtures/synthetic/reports directory.")


TEST_SECRET_KEY = "synthetic-pipeline-test-jwt-secret-key-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")
TEST_PII_SALT = "synthetic-pipeline-test-pii-hash-salt-2026"
SYNTHETIC_REPORTS_DIR = _resolve_synthetic_reports_dir()
CeleryCallList = list[tuple[tuple[Any, ...], dict[str, Any]]]


@pytest.fixture(autouse=True)
def configure_pipeline_test_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", TEST_FERNET_KEY)
    monkeypatch.setenv("PII_HASH_SALT", TEST_PII_SALT)
    monkeypatch.setenv("UPLOAD_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "5242880")
    monkeypatch.setenv("UPLOAD_CHUNK_SIZE_BYTES", "1048576")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    connection = engine.connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        seed_roles(session)
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


@pytest.fixture
def pipeline_client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def captured_celery_calls(monkeypatch: pytest.MonkeyPatch) -> CeleryCallList:
    calls: CeleryCallList = []

    def fake_delay(*args: Any, **kwargs: Any) -> None:
        calls.append((args, kwargs))

    monkeypatch.setattr(uploads_service.process_batch, "delay", fake_delay)
    return calls


@pytest.fixture
def bind_worker_session(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.worker.tasks.SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _create_facility(db: Session, *, code: str, name: str) -> Facility:
    facility = Facility(
        code=code,
        name=name,
        facility_type="health_centre",
        ward="Forest",
        is_pilot=True,
        is_active=True,
    )
    db.add(facility)
    db.flush()
    return facility


def _create_user_and_headers(
    db: Session,
    *,
    role_key: str,
    username: str,
    facility_id: uuid.UUID | None = None,
) -> tuple[User, dict[str, str]]:
    role = db.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        username=username,
        email=f"{username}@example.org",
        full_name=f"Synthetic {username}",
        password_hash=hash_password("SyntheticPassword123!"),
        role_id=role.id,
        facility_id=facility_id,
        totp_enabled=role.requires_totp,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token, _ = create_access_token(user_id=user.id, role_key=role.key, facility_id=facility_id)
    return user, {"Authorization": f"Bearer {token}"}


def _complete_single_chunk_upload(
    client: TestClient,
    headers: dict[str, str],
    *,
    filename: str,
    content_type: str,
    payload: bytes,
) -> str:
    init_resp = client.post(
        "/api/v1/uploads/init",
        headers=headers,
        json={
            "original_filename": filename,
            "content_type": content_type,
            "file_size_bytes": len(payload),
            "report_type": "amr_culture",
            "reporting_week_start": "2026-12-28",
        },
    )
    assert init_resp.status_code == 201, init_resp.text
    batch_id = init_resp.json()["batch_id"]

    chunk_resp = client.put(
        f"/api/v1/uploads/{batch_id}/chunks/0",
        headers=headers,
        files={"chunk": ("chunk.bin", payload, "application/octet-stream")},
        data={"chunk_sha256": _sha256(payload)},
    )
    assert chunk_resp.status_code == 200, chunk_resp.text

    complete_resp = client.post(
        f"/api/v1/uploads/{batch_id}/complete",
        headers=headers,
        json={"file_sha256": _sha256(payload)},
    )
    assert complete_resp.status_code == 200, complete_resp.text
    return batch_id


def _create_encrypted_batch_row(
    db: Session,
    *,
    facility_id: uuid.UUID,
    user_id: uuid.UUID,
    filename: str,
    content_type: str,
    raw_bytes: bytes | None,
    report_type: str = "amr_culture",
    upload_state: str = "completed",
    status_value: str = "uploaded",
    write_file: bool = True,
) -> UploadBatch:
    batch_id = uuid.uuid4()
    encrypted_path: str | None = None
    if write_file and raw_bytes is not None:
        encrypted_path = write_encrypted_batch(facility_id, batch_id, raw_bytes)
    batch = UploadBatch(
        id=batch_id,
        facility_id=facility_id,
        uploaded_by_user_id=user_id,
        report_type=report_type,
        original_filename=filename,
        content_type=content_type,
        file_size_bytes=len(raw_bytes) if raw_bytes is not None else 10,
        file_sha256=_sha256(raw_bytes) if raw_bytes is not None else None,
        encrypted_storage_path=encrypted_path,
        total_chunks=1,
        upload_state=upload_state,
        status=status_value,
    )
    db.add(batch)
    db.commit()
    return batch


def test_pipeline_end_to_end_transitions_parsing_to_scrubbed_in_memory_only(
    pipeline_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
    bind_worker_session: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facility = _create_facility(db_session, code="SYN-PIP-01", name="Pipeline Pilot Clinic")
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="pip_tech_1", facility_id=facility.id
    )

    csv_payload = (
        "Lab No,Patient Name,Phone,Facility,Specimen,Organism,Antibiotic,Result,Date\n"
        "SYN-PIP-101,Neema Mwasongwe,+255712345678,Ruanda Health Centre,Urine,"
        "Escherichia coli,Ciprofloxacin,R,2026-12-28\n"
        "SYN-PIP-102,Juma Kalinga,0754987654,Ruanda Health Centre,Blood,"
        "Staphylococcus aureus,Oxacillin,S,2026-12-28\n"
    ).encode("utf-8")

    batch_id = _complete_single_chunk_upload(
        pipeline_client,
        tech_headers,
        filename="weekly_amr.csv",
        content_type="text/csv",
        payload=csv_payload,
    )
    assert captured_celery_calls == [((batch_id,), {})]

    pre_detail = pipeline_client.get(f"/api/v1/uploads/batches/{batch_id}", headers=tech_headers)
    assert pre_detail.status_code == 200
    assert pre_detail.json()["status"] == "uploaded"
    assert pre_detail.json()["scrub_summary"] is None
    assert pre_detail.json()["scrub_report_json"] is None

    observed_intermediate_statuses: list[str] = []

    def spying_parse_document(*args: Any, **kwargs: Any):
        mid_batch = db_session.scalar(
            select(UploadBatch).where(UploadBatch.id == uuid.UUID(batch_id))
        )
        assert mid_batch is not None
        observed_intermediate_statuses.append(mid_batch.status)
        return real_parse_document(*args, **kwargs)

    monkeypatch.setattr(ingestion_pipeline, "parse_document", spying_parse_document)

    result = process_batch(batch_id)
    assert result == {"batch_id": batch_id, "status": "scrubbed"}
    assert observed_intermediate_statuses == ["parsing"]

    db_batch = db_session.scalar(select(UploadBatch).where(UploadBatch.id == uuid.UUID(batch_id)))
    assert db_batch is not None
    assert db_batch.upload_state == "completed"
    assert db_batch.status == "scrubbed"
    assert db_batch.scrubbed_text is not None
    assert_text_only_payload(db_batch.scrubbed_text)

    for raw_pii in (
        "SYN-PIP-101",
        "SYN-PIP-102",
        "Neema Mwasongwe",
        "Juma Kalinga",
        "+255712345678",
        "0754987654",
    ):
        assert raw_pii not in db_batch.scrubbed_text

    assert len(LAB_HASH_TOKEN_RE.findall(db_batch.scrubbed_text)) == 2
    assert REDACTED_PERSON_TOKEN in db_batch.scrubbed_text
    assert REDACTED_PHONE_TOKEN in db_batch.scrubbed_text
    assert "Escherichia coli" in db_batch.scrubbed_text
    assert "Ciprofloxacin" in db_batch.scrubbed_text

    # In-memory decryption only: storage root must contain only the single encrypted .enc file.
    files_on_disk = [path for path in get_storage_root().rglob("*") if path.is_file()]
    assert len(files_on_disk) == 1
    assert files_on_disk[0].suffix == ".enc"

    scrub_report = db_batch.scrub_report_json
    assert scrub_report is not None
    assert scrub_report["schema_version"] == "1.0"
    assert scrub_report["parser_used"] == "csv"
    assert scrub_report["ocr_used"] is False
    assert scrub_report["lab_hashes_generated"] == 2
    assert scrub_report["redaction_counts"]["person"] == 2
    assert scrub_report["redaction_counts"]["phone"] == 2
    assert scrub_report["redaction_counts"]["lab_number"] == 2
    assert scrub_report["total_redactions"] == 6
    assert scrub_report["error_code"] is None
    assert scrub_report["error_message"] is None

    audit_entry = db_session.scalar(
        select(AuditLog).where(
            AuditLog.resource_id == batch_id,
            AuditLog.action == AUDIT_ACTION_BATCH_SCRUBBED,
        )
    )
    assert audit_entry is not None
    assert audit_entry.actor_user_id is None
    assert audit_entry.facility_id == facility.id
    assert audit_entry.metadata_json is not None
    assert audit_entry.metadata_json["parser_used"] == "csv"
    assert audit_entry.metadata_json["ocr_used"] is False
    assert audit_entry.metadata_json["total_redactions"] == 6
    assert audit_entry.metadata_json["lab_hashes_generated"] == 2
    assert isinstance(audit_entry.metadata_json["duration_ms"], int)
    audit_json = json.dumps(audit_entry.metadata_json)
    for forbidden in ("Neema", "Mwasongwe", "+255712345678", "SYN-PIP-101", TEST_PII_SALT):
        assert forbidden not in audit_json

    list_resp = pipeline_client.get("/api/v1/uploads/batches", headers=tech_headers)
    assert list_resp.status_code == 200
    item = list_resp.json()["items"][0]
    assert item["status"] == "scrubbed"
    assert item["scrub_summary"] == {
        "parser_used": "csv",
        "ocr_used": False,
        "total_redactions": 6,
        "error_code": None,
    }
    assert "scrubbed_text" not in item
    assert "encrypted_storage_path" not in item

    detail_resp = pipeline_client.get(f"/api/v1/uploads/batches/{batch_id}", headers=tech_headers)
    assert detail_resp.status_code == 200
    detail_body = detail_resp.json()
    assert detail_body["status"] == "scrubbed"
    assert detail_body["scrub_summary"] == item["scrub_summary"]
    assert detail_body["scrub_report_json"]["parser_used"] == "csv"
    assert detail_body["scrub_report_json"]["redaction_counts"]["person"] == 2
    assert "scrubbed_text" not in detail_body
    assert "encrypted_storage_path" not in detail_body
    detail_text = json.dumps(detail_body)
    for raw_pii in ("Neema Mwasongwe", "+255712345678", "SYN-PIP-101"):
        assert raw_pii not in detail_text


def test_pipeline_ocr_image_end_to_end(
    pipeline_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
    bind_worker_session: None,
) -> None:
    facility = _create_facility(db_session, code="SYN-PIP-OCR", name="OCR Pipeline Clinic")
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="pip_ocr_tech", facility_id=facility.id
    )

    image_bytes = (SYNTHETIC_REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    batch_id = _complete_single_chunk_upload(
        pipeline_client,
        tech_headers,
        filename="en_scanned_slip.png",
        content_type="image/png",
        payload=image_bytes,
    )
    assert captured_celery_calls == [((batch_id,), {})]

    result = process_batch(batch_id)
    assert result == {"batch_id": batch_id, "status": "scrubbed"}

    detail_resp = pipeline_client.get(f"/api/v1/uploads/batches/{batch_id}", headers=tech_headers)
    assert detail_resp.status_code == 200
    body = detail_resp.json()
    assert body["scrub_summary"]["parser_used"] == "image_ocr"
    assert body["scrub_summary"]["ocr_used"] is True
    assert body["scrub_summary"]["error_code"] is None
    assert body["scrub_report_json"]["ocr_engine"] == "tesseract_eng_swa"
    assert body["scrub_report_json"]["char_count"] > 0
    assert "scrubbed_text" not in body


def test_pipeline_idempotency_skips_already_processed_and_incomplete_batches(
    db_session: Session,
    bind_worker_session: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facility = _create_facility(db_session, code="SYN-PIP-IDEM", name="Idempotency Clinic")
    user, _ = _create_user_and_headers(
        db_session, role_key="lab_tech", username="pip_idem_tech", facility_id=facility.id
    )

    csv_bytes = (
        b"Lab No,Specimen,Organism,Antibiotic,Result\n"
        b"SYN-IDEM-1,Urine,Escherichia coli,CIP,R\n"
    )
    batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="idem.csv",
        content_type="text/csv",
        raw_bytes=csv_bytes,
    )

    assert process_batch(str(batch.id)) == {"batch_id": str(batch.id), "status": "scrubbed"}
    db_session.refresh(batch)
    first_scrubbed_text = batch.scrubbed_text
    first_report = dict(batch.scrub_report_json or {})

    def fail_if_read_again(_path: str) -> bytes:
        raise AssertionError("read_encrypted_batch must not run on already-processed batches")

    monkeypatch.setattr(ingestion_pipeline, "read_encrypted_batch", fail_if_read_again)

    for status_value in (
        "scrubbed",
        "extracting",
        "needs_review",
        "approved",
        "rejected",
        "parsing",
    ):
        batch.status = status_value
        db_session.commit()
        assert process_batch(str(batch.id)) == {"batch_id": str(batch.id), "status": status_value}
        db_session.refresh(batch)
        assert batch.scrubbed_text == first_scrubbed_text
        assert batch.scrub_report_json == first_report

    for state_value in ("uploading", "aborted", "failed"):
        batch.upload_state = state_value
        batch.status = "uploaded"
        db_session.commit()
        assert process_batch(str(batch.id)) == {"batch_id": str(batch.id), "status": state_value}

    scrub_audits = db_session.scalars(
        select(AuditLog).where(
            AuditLog.resource_id == str(batch.id),
            AuditLog.action == AUDIT_ACTION_BATCH_SCRUBBED,
        )
    ).all()
    assert len(scrub_audits) == 1

    missing_id = str(uuid.uuid4())
    assert process_batch(missing_id) == {"batch_id": missing_id, "status": "not_found"}


def test_pipeline_failure_modes_set_failed_state_and_sanitize_logs(
    db_session: Session,
    bind_worker_session: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    facility = _create_facility(db_session, code="SYN-PIP-FAIL", name="Failure Modes Clinic")
    user, _ = _create_user_and_headers(
        db_session, role_key="lab_tech", username="pip_fail_tech", facility_id=facility.id
    )

    decrypt_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="tampered.csv",
        content_type="text/csv",
        raw_bytes=b"Lab No,Result\nSYN-1,R\n",
    )
    assert decrypt_batch.encrypted_storage_path is not None
    resolve_storage_path(decrypt_batch.encrypted_storage_path).write_bytes(b"corrupt-ciphertext")
    assert process_batch(str(decrypt_batch.id)) == {
        "batch_id": str(decrypt_batch.id),
        "status": "failed",
    }
    db_session.refresh(decrypt_batch)
    assert decrypt_batch.upload_state == "failed"
    assert decrypt_batch.scrubbed_text is None
    assert decrypt_batch.scrub_report_json is not None
    assert decrypt_batch.scrub_report_json["error_code"] == "decryption_failed"
    assert decrypt_batch.scrub_report_json["parser_used"] == "csv"
    assert decrypt_batch.scrub_report_json["ocr_used"] is False

    decrypt_image_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="tampered_scan.png",
        content_type="image/png",
        raw_bytes=b"fake-image",
    )
    assert decrypt_image_batch.encrypted_storage_path is not None
    resolve_storage_path(decrypt_image_batch.encrypted_storage_path).write_bytes(b"bad-cipher")
    assert process_batch(str(decrypt_image_batch.id)) == {
        "batch_id": str(decrypt_image_batch.id),
        "status": "failed",
    }
    db_session.refresh(decrypt_image_batch)
    assert decrypt_image_batch.scrub_report_json is not None
    assert decrypt_image_batch.scrub_report_json["error_code"] == "decryption_failed"
    assert decrypt_image_batch.scrub_report_json["ocr_used"] is False

    missing_file_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="missing.csv",
        content_type="text/csv",
        raw_bytes=b"a,b\n1,2\n",
    )
    assert missing_file_batch.encrypted_storage_path is not None
    resolve_storage_path(missing_file_batch.encrypted_storage_path).unlink()
    assert process_batch(str(missing_file_batch.id)) == {
        "batch_id": str(missing_file_batch.id),
        "status": "failed",
    }
    db_session.refresh(missing_file_batch)
    assert missing_file_batch.upload_state == "failed"
    assert missing_file_batch.scrub_report_json is not None
    assert missing_file_batch.scrub_report_json["error_code"] == "missing_encrypted_file"

    corrupt_pdf = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="broken.pdf",
        content_type="application/pdf",
        raw_bytes=b"Amina-not-a-valid-pdf-document",
    )
    with caplog.at_level(logging.WARNING):
        assert process_batch(str(corrupt_pdf.id)) == {
            "batch_id": str(corrupt_pdf.id),
            "status": "failed",
        }
    db_session.refresh(corrupt_pdf)
    assert corrupt_pdf.upload_state == "failed"
    assert corrupt_pdf.scrub_report_json is not None
    assert corrupt_pdf.scrub_report_json["error_code"] == "corrupted_file"
    assert "Amina" not in caplog.text

    empty_csv = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="empty.csv",
        content_type="text/csv",
        raw_bytes=b"   \n\t\n",
    )
    assert process_batch(str(empty_csv.id)) == {
        "batch_id": str(empty_csv.id),
        "status": "failed",
    }
    db_session.refresh(empty_csv)
    assert empty_csv.upload_state == "failed"
    assert empty_csv.scrub_report_json is not None
    assert empty_csv.scrub_report_json["error_code"] == "empty_file"

    monkeypatch.setenv("OCR_MAX_IMAGE_PIXELS", "100000")
    get_settings.cache_clear()
    oversized_img = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="en_scanned_slip.png",
        content_type="image/png",
        raw_bytes=(SYNTHETIC_REPORTS_DIR / "en_scanned_slip.png").read_bytes(),
    )
    assert process_batch(str(oversized_img.id)) == {
        "batch_id": str(oversized_img.id),
        "status": "failed",
    }
    db_session.refresh(oversized_img)
    assert oversized_img.upload_state == "failed"
    assert oversized_img.scrub_report_json is not None
    assert oversized_img.scrub_report_json["error_code"] == "file_limit_exceeded"
    assert oversized_img.scrub_report_json["ocr_used"] is False
    monkeypatch.setenv("OCR_MAX_IMAGE_PIXELS", "25000000")
    get_settings.cache_clear()

    unsupported_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="secret_patient_name.weirdext",
        content_type="text/csv",
        raw_bytes=b"hello",
    )
    assert process_batch(str(unsupported_batch.id)) == {
        "batch_id": str(unsupported_batch.id),
        "status": "failed",
    }
    db_session.refresh(unsupported_batch)
    assert unsupported_batch.upload_state == "failed"
    assert unsupported_batch.scrub_report_json is not None
    assert unsupported_batch.scrub_report_json["error_code"] == "unsupported_format"
    assert unsupported_batch.scrub_report_json["parser_used"] is None
    assert "weirdext" not in (unsupported_batch.scrub_report_json["error_message"] or "")
    assert "secret_patient_name" not in (unsupported_batch.scrub_report_json["error_message"] or "")

    cholera_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="cholera.csv",
        content_type="text/csv",
        raw_bytes=b"a,b\n1,2\n",
        report_type="cholera_outbreak",
    )
    assert process_batch(str(cholera_batch.id)) == {
        "batch_id": str(cholera_batch.id),
        "status": "failed",
    }
    db_session.refresh(cholera_batch)
    assert cholera_batch.upload_state == "failed"
    assert cholera_batch.scrub_report_json is not None
    assert cholera_batch.scrub_report_json["error_code"] == "unsupported_report_type"

    guard_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="guard.csv",
        content_type="text/csv",
        raw_bytes=b"Specimen,Result\nUrine,R\n",
    )

    def fail_guard(_payload: object) -> str:
        raise TextOnlyPayloadError("data:image/png;base64,iVBORw0KGgoAAA leaked")

    monkeypatch.setattr(ingestion_pipeline, "assert_text_only_payload", fail_guard)
    assert process_batch(str(guard_batch.id)) == {
        "batch_id": str(guard_batch.id),
        "status": "failed",
    }
    db_session.refresh(guard_batch)
    assert guard_batch.scrub_report_json is not None
    assert guard_batch.scrub_report_json["error_code"] == "text_only_guard_failed"
    assert "iVBORw0KGgo" not in (guard_batch.scrub_report_json["error_message"] or "")
    monkeypatch.setattr(ingestion_pipeline, "assert_text_only_payload", assert_text_only_payload)

    parse_pii_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="ocr_error.png",
        content_type="image/png",
        raw_bytes=b"dummy",
    )

    def fail_parse_with_pii(*_args: Any, **_kwargs: Any):
        raise DocumentParseError(
            "ocr_failed", "Tesseract failed on Amina Mwambene +255712000111 SYN-SECRET-77"
        )

    monkeypatch.setattr(ingestion_pipeline, "parse_document", fail_parse_with_pii)
    assert process_batch(str(parse_pii_batch.id)) == {
        "batch_id": str(parse_pii_batch.id),
        "status": "failed",
    }
    db_session.refresh(parse_pii_batch)
    assert parse_pii_batch.scrub_report_json is not None
    assert parse_pii_batch.scrub_report_json["error_code"] == "ocr_failed"
    assert parse_pii_batch.scrub_report_json["ocr_used"] is True
    for leaked_value in ("Amina Mwambene", "+255712000111", "SYN-SECRET-77"):
        assert leaked_value not in json.dumps(parse_pii_batch.scrub_report_json)

    pii_crash_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="crash.csv",
        content_type="text/csv",
        raw_bytes=b"Specimen,Result\nUrine,R\n",
    )

    def explode_with_pii(*_args: Any, **_kwargs: Any):
        raise RuntimeError("Failed near Patient Amina Mwambene +255712000111 SYN-SECRET-99")

    monkeypatch.setattr(ingestion_pipeline, "parse_document", explode_with_pii)
    with caplog.at_level(logging.WARNING, logger="app.services.ingestion_pipeline"):
        assert process_batch(str(pii_crash_batch.id)) == {
            "batch_id": str(pii_crash_batch.id),
            "status": "failed",
        }
    db_session.refresh(pii_crash_batch)
    assert pii_crash_batch.upload_state == "failed"
    assert pii_crash_batch.scrub_report_json is not None
    assert pii_crash_batch.scrub_report_json["error_code"] == "processing_failed"

    failed_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.resource_id == str(pii_crash_batch.id),
            AuditLog.action == AUDIT_ACTION_BATCH_PARSE_FAILED,
        )
    )
    assert failed_audit is not None
    assert failed_audit.metadata_json == {
        "error_code": "processing_failed",
        "parser_used": "csv",
    }

    combined_surface = (
        json.dumps(pii_crash_batch.scrub_report_json)
        + json.dumps(failed_audit.metadata_json)
        + caplog.text
    )
    for leaked_value in ("Amina Mwambene", "+255712000111", "SYN-SECRET-99"):
        assert leaked_value not in combined_surface

    assert sanitize_audit_metadata(
        {
            "parser_used": "csv",
            "scrubbed_text": "must be stripped",
            "raw_text": "must be stripped",
        }
    ) == {"parser_used": "csv"}

    monkeypatch.setattr(ingestion_pipeline, "parse_document", real_parse_document)
    monkeypatch.setenv("OCR_ENGINE", "unsupported_custom_engine")
    get_settings.cache_clear()
    bad_ocr_cfg_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="en_scanned_slip.png",
        content_type="image/png",
        raw_bytes=(SYNTHETIC_REPORTS_DIR / "en_scanned_slip.png").read_bytes(),
    )
    assert process_batch(str(bad_ocr_cfg_batch.id)) == {
        "batch_id": str(bad_ocr_cfg_batch.id),
        "status": "failed",
    }
    db_session.refresh(bad_ocr_cfg_batch)
    assert bad_ocr_cfg_batch.scrub_report_json is not None
    assert bad_ocr_cfg_batch.scrub_report_json["error_code"] == "ocr_config_error"
    assert "unsupported_custom_engine" not in json.dumps(bad_ocr_cfg_batch.scrub_report_json)
    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    get_settings.cache_clear()

    no_path_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="no_path.csv",
        content_type="text/csv",
        raw_bytes=None,
        write_file=False,
    )
    assert process_batch(str(no_path_batch.id)) == {
        "batch_id": str(no_path_batch.id),
        "status": "failed",
    }
    db_session.refresh(no_path_batch)
    assert no_path_batch.upload_state == "failed"
    assert no_path_batch.scrub_report_json is not None
    assert no_path_batch.scrub_report_json["error_code"] == "missing_encrypted_file"

    deleted_raw_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="retained_expired.csv",
        content_type="text/csv",
        raw_bytes=b"Lab No,Result\nSYN-RET-1,R\n",
    )
    deleted_raw_batch.raw_deleted_at = datetime.now(UTC)
    db_session.commit()
    assert process_batch(str(deleted_raw_batch.id)) == {
        "batch_id": str(deleted_raw_batch.id),
        "status": "failed",
    }
    db_session.refresh(deleted_raw_batch)
    assert deleted_raw_batch.scrub_report_json is not None
    assert deleted_raw_batch.scrub_report_json["error_code"] == "missing_encrypted_file"

    monkeypatch.setenv("PII_HASH_SALT", "change_me_never_store_in_db")
    get_settings.cache_clear()
    bad_salt_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="bad_salt.csv",
        content_type="text/csv",
        raw_bytes=b"Lab No,Result\nSYN-SALT-1,R\n",
    )
    assert process_batch(str(bad_salt_batch.id)) == {
        "batch_id": str(bad_salt_batch.id),
        "status": "failed",
    }
    db_session.refresh(bad_salt_batch)
    assert bad_salt_batch.upload_state == "failed"
    assert bad_salt_batch.scrub_report_json is not None
    assert bad_salt_batch.scrub_report_json["error_code"] == "pii_config_error"
    assert "change_me_never_store_in_db" not in json.dumps(bad_salt_batch.scrub_report_json)
    monkeypatch.setenv("PII_HASH_SALT", TEST_PII_SALT)
    get_settings.cache_clear()

    with pytest.raises(ValueError, match="Invalid batch_id UUID") as exc_info:
        process_batch("Amina Mwambene +255712000111")
    assert "Amina" not in str(exc_info.value)

    aborted_mid_parse_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility.id,
        user_id=user.id,
        filename="aborted_mid_parse.csv",
        content_type="text/csv",
        raw_bytes=b"Lab No,Result\nSYN-MID-1,R\n",
    )

    def abort_during_parse(*args: Any, **kwargs: Any):
        row = db_session.scalar(
            select(UploadBatch).where(UploadBatch.id == aborted_mid_parse_batch.id)
        )
        assert row is not None
        row.upload_state = "aborted"
        db_session.commit()
        return real_parse_document(*args, **kwargs)

    monkeypatch.setattr(ingestion_pipeline, "parse_document", abort_during_parse)
    assert process_batch(str(aborted_mid_parse_batch.id)) == {
        "batch_id": str(aborted_mid_parse_batch.id),
        "status": "aborted",
    }
    db_session.refresh(aborted_mid_parse_batch)
    assert aborted_mid_parse_batch.upload_state == "aborted"
    assert aborted_mid_parse_batch.scrubbed_text is None
    monkeypatch.setattr(ingestion_pipeline, "parse_document", real_parse_document)


def test_batch_detail_rbac_facility_scoping_and_field_stripping(
    pipeline_client: TestClient,
    db_session: Session,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-DET-A", name="Detail Clinic A")
    facility_b = _create_facility(db_session, code="SYN-DET-B", name="Detail Clinic B")
    facility_c = _create_facility(db_session, code="SYN-DET-C", name="Detail Clinic C")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="det_admin"
    )
    _, cmoh_headers = _create_user_and_headers(db_session, role_key="cmoh", username="det_cmoh")
    _, city_headers = _create_user_and_headers(
        db_session, role_key="city_health_staff", username="det_city"
    )
    _, eval_headers = _create_user_and_headers(
        db_session, role_key="evaluator", username="det_eval"
    )
    _, clinician_headers = _create_user_and_headers(
        db_session, role_key="clinician", username="det_clinician"
    )
    tech_a, tech_a_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="det_tech_a", facility_id=facility_a.id
    )
    _, tech_b_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="det_tech_b", facility_id=facility_b.id
    )
    _, mgr_a_headers = _create_user_and_headers(
        db_session, role_key="facility_manager", username="det_mgr_a", facility_id=facility_a.id
    )
    _, mgr_b_headers = _create_user_and_headers(
        db_session, role_key="facility_manager", username="det_mgr_b", facility_id=facility_b.id
    )
    sup_b, sup_b_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_b", facility_id=facility_b.id
    )
    sup_c, sup_c_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="det_sup_c", facility_id=facility_c.id
    )

    now = datetime.now(UTC)
    db_session.add_all(
        [
            FacilityBackupApprover(
                facility_id=facility_a.id,
                user_id=sup_b.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=5),
            ),
            FacilityBackupApprover(
                facility_id=facility_a.id,
                user_id=sup_c.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=10),
                ends_at=now - timedelta(days=1),
            ),
        ]
    )
    db_session.flush()

    batch_a = _create_encrypted_batch_row(
        db_session,
        facility_id=facility_a.id,
        user_id=tech_a.id,
        filename="detail_a.csv",
        content_type="text/csv",
        raw_bytes=b"Specimen,Result\nUrine,R\n",
        status_value="scrubbed",
    )
    batch_a.scrubbed_text = "INTERNAL_SCRUBBED_TEXT_MUST_NEVER_BE_RETURNED"
    batch_a.scrub_report_json = {
        "schema_version": "1.0",
        "parser_used": "csv",
        "ocr_used": False,
        "ocr_engine": None,
        "page_count": 1,
        "row_count": 1,
        "char_count": 44,
        "redaction_counts": {
            "person": 1,
            "phone": 1,
            "lab_number": 1,
            "email": 0,
            "id_number": 0,
            "address": 0,
        },
        "total_redactions": 3,
        "lab_hashes_generated": 1,
        "duration_ms": 12,
        "completed_at": "2026-12-30T10:00:00Z",
        "error_code": None,
        "error_message": None,
        "unexpected_raw_field": "SHOULD_BE_STRIPPED_BY_SCHEMA",
    }
    db_session.commit()

    url = f"/api/v1/uploads/batches/{batch_a.id}"
    assert pipeline_client.get(url).status_code == 401
    assert pipeline_client.get(url, headers=clinician_headers).status_code == 403
    assert pipeline_client.get(url, headers=tech_b_headers).status_code == 403
    assert pipeline_client.get(url, headers=mgr_b_headers).status_code == 403
    assert pipeline_client.get(url, headers=sup_c_headers).status_code == 403

    for allowed_headers in (
        tech_a_headers,
        mgr_a_headers,
        sup_b_headers,
        admin_headers,
        cmoh_headers,
        city_headers,
        eval_headers,
    ):
        resp = pipeline_client.get(url, headers=allowed_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == str(batch_a.id)
        assert body["scrub_report_json"]["total_redactions"] == 3
        assert "scrubbed_text" not in body
        assert "encrypted_storage_path" not in body
        assert "INTERNAL_SCRUBBED_TEXT_MUST_NEVER_BE_RETURNED" not in resp.text
        assert "SHOULD_BE_STRIPPED_BY_SCHEMA" not in resp.text

    assert (
        pipeline_client.get(
            f"/api/v1/uploads/batches/{uuid.uuid4()}", headers=admin_headers
        ).status_code
        == 404
    )

    batch_a.scrub_report_json = {
        "schema_version": "   ",
        "parser_used": "   ",
        "ocr_used": "false",
        "page_count": -3,
        "row_count": "not-an-int",
        "char_count": True,
        "redaction_counts": {"person": -2, "phone": "5", "lab_number": 2},
        "total_redactions": -10,
        "lab_hashes_generated": -1,
        "duration_ms": -5,
        "completed_at": "   ",
        "error_code": "   ",
    }
    db_session.commit()
    malformed_detail = pipeline_client.get(url, headers=tech_a_headers)
    assert malformed_detail.status_code == 200
    malformed_body = malformed_detail.json()
    assert malformed_body["scrub_summary"] == {
        "parser_used": None,
        "ocr_used": False,
        "total_redactions": 0,
        "error_code": None,
    }
    assert malformed_body["scrub_report_json"] == {
        "schema_version": "1.0",
        "parser_used": None,
        "ocr_used": False,
        "ocr_engine": None,
        "page_count": 0,
        "row_count": 0,
        "char_count": 0,
        "redaction_counts": {
            "person": 0,
            "phone": 0,
            "lab_number": 2,
            "email": 0,
            "id_number": 0,
            "address": 0,
        },
        "total_redactions": 0,
        "lab_hashes_generated": 0,
        "duration_ms": 0,
        "completed_at": None,
        "error_code": None,
        "error_message": None,
    }


def test_reprocess_batch_rbac_state_guards_audit_and_recovery(
    pipeline_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
    bind_worker_session: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-REP-A", name="Reprocess Clinic A")
    facility_b = _create_facility(db_session, code="SYN-REP-B", name="Reprocess Clinic B")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="rep_admin"
    )
    tech_a, tech_a_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="rep_tech_a", facility_id=facility_a.id
    )
    _, sup_a_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="rep_sup_a", facility_id=facility_a.id
    )
    _, tech_b_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="rep_tech_b", facility_id=facility_b.id
    )
    sup_b, sup_b_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="rep_sup_b", facility_id=facility_b.id
    )

    # Even an active backup approver from Facility B must be blocked from reprocessing Facility A.
    db_session.add(
        FacilityBackupApprover(
            facility_id=facility_a.id,
            user_id=sup_b.id,
            assigned_by_user_id=admin.id,
            is_active=True,
        )
    )
    db_session.flush()

    valid_csv = (
        b"Lab No,Patient Name,Specimen,Organism,Antibiotic,Result\n"
        b"SYN-REP-01,Baraka Nyerere,Urine,Escherichia coli,Ciprofloxacin,R\n"
    )
    failed_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility_a.id,
        user_id=tech_a.id,
        filename="retry_me.csv",
        content_type="text/csv",
        raw_bytes=valid_csv,
        upload_state="failed",
        status_value="parsing",
    )
    failed_batch.scrub_report_json = {
        "schema_version": "1.0",
        "parser_used": "csv",
        "ocr_used": False,
        "total_redactions": 0,
        "error_code": "processing_failed",
        "error_message": "Previous failure.",
    }
    db_session.commit()

    url = f"/api/v1/uploads/batches/{failed_batch.id}/reprocess"

    assert pipeline_client.post(url).status_code == 401
    for role_key in (
        "admin",
        "cmoh",
        "facility_manager",
        "city_health_staff",
        "clinician",
        "evaluator",
    ):
        fac_id = facility_a.id if role_key == "facility_manager" else None
        headers = (
            admin_headers
            if role_key == "admin"
            else _create_user_and_headers(
                db_session,
                role_key=role_key,
                username=f"rep_denied_{role_key}",
                facility_id=fac_id,
            )[1]
        )
        assert pipeline_client.post(url, headers=headers).status_code == 403

    assert pipeline_client.post(url, headers=tech_b_headers).status_code == 403
    assert pipeline_client.post(url, headers=sup_b_headers).status_code == 403
    assert (
        pipeline_client.post(
            f"/api/v1/uploads/batches/{uuid.uuid4()}/reprocess", headers=tech_a_headers
        ).status_code
        == 404
    )

    reprocess_resp = pipeline_client.post(url, headers=tech_a_headers)
    assert reprocess_resp.status_code == 202
    body = reprocess_resp.json()
    assert body["id"] == str(failed_batch.id)
    assert body["upload_state"] == "completed"
    assert body["status"] == "uploaded"
    assert body["scrub_summary"] is None
    assert captured_celery_calls == [((str(failed_batch.id),), {})]

    reprocess_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.resource_id == str(failed_batch.id),
            AuditLog.action == AUDIT_ACTION_BATCH_REPROCESS_REQUESTED,
        )
    )
    assert reprocess_audit is not None
    assert reprocess_audit.actor_user_id == tech_a.id
    assert reprocess_audit.facility_id == facility_a.id
    assert reprocess_audit.metadata_json == {
        "previous_upload_state": "failed",
        "previous_status": "parsing",
    }

    # Reprocessing a stuck completed+uploaded batch is also allowed for own-facility supervisor.
    requeue_resp = pipeline_client.post(url, headers=sup_a_headers)
    assert requeue_resp.status_code == 202
    assert len(captured_celery_calls) == 2

    # Running worker now succeeds end to end.
    assert process_batch(str(failed_batch.id)) == {
        "batch_id": str(failed_batch.id),
        "status": "scrubbed",
    }

    # Disallowed states must return 400.
    disallowed_states = [
        ("uploading", "uploaded"),
        ("aborted", "uploaded"),
        ("completed", "parsing"),
        ("completed", "scrubbed"),
        ("completed", "extracting"),
        ("completed", "needs_review"),
        ("completed", "approved"),
        ("completed", "rejected"),
    ]
    for upload_state, batch_status in disallowed_states:
        failed_batch.upload_state = upload_state
        failed_batch.status = batch_status
        db_session.commit()
        resp = pipeline_client.post(url, headers=tech_a_headers)
        assert resp.status_code == 400, (
            f"Expected 400 for ({upload_state}, {batch_status}), got {resp.status_code}"
        )

    # Failed batch without an encrypted file on disk cannot be reprocessed.
    no_file_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility_a.id,
        user_id=tech_a.id,
        filename="no_file.csv",
        content_type="text/csv",
        raw_bytes=None,
        upload_state="failed",
        status_value="uploaded",
        write_file=False,
    )
    assert (
        pipeline_client.post(
            f"/api/v1/uploads/batches/{no_file_batch.id}/reprocess", headers=tech_a_headers
        ).status_code
        == 400
    )

    # Failed batch with an inactive report_type cannot be reprocessed.
    inactive_rt_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility_a.id,
        user_id=tech_a.id,
        filename="cholera_failed.csv",
        content_type="text/csv",
        raw_bytes=valid_csv,
        report_type="cholera_outbreak",
        upload_state="failed",
        status_value="uploaded",
    )
    assert (
        pipeline_client.post(
            f"/api/v1/uploads/batches/{inactive_rt_batch.id}/reprocess", headers=tech_a_headers
        ).status_code
        == 400
    )

    # Failed batch whose raw encrypted file was removed by retention policy cannot be reprocessed.
    retention_deleted_batch = _create_encrypted_batch_row(
        db_session,
        facility_id=facility_a.id,
        user_id=tech_a.id,
        filename="expired_raw.csv",
        content_type="text/csv",
        raw_bytes=valid_csv,
        upload_state="failed",
        status_value="parsing",
    )
    retention_deleted_batch.raw_deleted_at = datetime.now(UTC)
    db_session.commit()
    assert (
        pipeline_client.post(
            f"/api/v1/uploads/batches/{retention_deleted_batch.id}/reprocess",
            headers=tech_a_headers,
        ).status_code
        == 400
    )

    # Reprocess survives transient broker failure cleanly without logging broker credentials.
    failed_batch.upload_state = "failed"
    failed_batch.status = "parsing"
    db_session.commit()

    def broken_delay(*_args: Any, **_kwargs: Any) -> None:
        raise ConnectionError("Error connecting to redis://:super_secret_redis_pw@redis:6379/0")

    monkeypatch.setattr(uploads_service.process_batch, "delay", broken_delay)
    with caplog.at_level(logging.ERROR, logger="app.services.uploads"):
        resilient_resp = pipeline_client.post(url, headers=tech_a_headers)
    assert resilient_resp.status_code == 202
    assert resilient_resp.json()["upload_state"] == "completed"
    assert resilient_resp.json()["status"] == "uploaded"
    assert f"batch_id={failed_batch.id}" in caplog.text
    assert "super_secret_redis_pw" not in caplog.text


def test_concurrent_process_batch_runs_only_once_via_row_lock() -> None:
    suffix = uuid.uuid4().hex[:8]
    raw_csv = (
        b"Lab No,Patient Name,Specimen,Organism,Antibiotic,Result\n"
        b"SYN-CON-99,Asha Mwakalinga,Urine,Escherichia coli,Ciprofloxacin,R\n"
    )
    created_facility_id: uuid.UUID | None = None
    created_user_id: uuid.UUID | None = None
    created_batch_id: uuid.UUID | None = None
    encrypted_path: str | None = None

    setup_db = SessionLocal()
    try:
        seed_roles(setup_db)
        facility = _create_facility(
            setup_db, code=f"SYN-PCON-{suffix}", name=f"Pipeline Concurrency {suffix}"
        )
        user, _ = _create_user_and_headers(
            setup_db,
            role_key="lab_tech",
            username=f"pcon_tech_{suffix}",
            facility_id=facility.id,
        )
        setup_db.commit()
        created_facility_id = facility.id
        created_user_id = user.id

        batch = _create_encrypted_batch_row(
            setup_db,
            facility_id=facility.id,
            user_id=user.id,
            filename="concurrent.csv",
            content_type="text/csv",
            raw_bytes=raw_csv,
        )
        created_batch_id = batch.id
        encrypted_path = batch.encrypted_storage_path

        barrier = threading.Barrier(2)

        def run_worker() -> str:
            barrier.wait(timeout=5)
            outcome = process_batch(str(batch.id))
            return outcome["status"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(run_worker)
            f2 = pool.submit(run_worker)
            statuses = sorted([f1.result(), f2.result()])

        assert statuses in (["parsing", "scrubbed"], ["scrubbed", "scrubbed"])

        verify_db = SessionLocal()
        try:
            stored = verify_db.scalar(select(UploadBatch).where(UploadBatch.id == batch.id))
            assert stored is not None
            assert stored.upload_state == "completed"
            assert stored.status == "scrubbed"
            assert stored.scrubbed_text is not None
            assert "Asha Mwakalinga" not in stored.scrubbed_text
            assert "SYN-CON-99" not in stored.scrubbed_text

            scrub_audits = verify_db.scalars(
                select(AuditLog).where(
                    AuditLog.resource_id == str(batch.id),
                    AuditLog.action == AUDIT_ACTION_BATCH_SCRUBBED,
                )
            ).all()
            assert len(scrub_audits) == 1
        finally:
            verify_db.close()
    finally:
        setup_db.close()
        if encrypted_path:
            delete_encrypted_batch(encrypted_path)
        cleanup_db = SessionLocal()
        try:
            if created_batch_id is not None:
                cleanup_db.execute(
                    delete(AuditLog).where(AuditLog.resource_id == str(created_batch_id))
                )
                cleanup_db.execute(delete(UploadBatch).where(UploadBatch.id == created_batch_id))
            if created_user_id is not None:
                cleanup_db.execute(delete(User).where(User.id == created_user_id))
            if created_facility_id is not None:
                cleanup_db.execute(delete(Facility).where(Facility.id == created_facility_id))
            cleanup_db.commit()
        finally:
            cleanup_db.close()
