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
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal, engine, get_db
from app.core.security import create_access_token, hash_password
from app.core.storage import (
    StorageDecryptionError,
    StoragePathError,
    build_temp_batch_dir,
    decrypt_bytes,
    delete_encrypted_batch,
    encrypt_bytes,
    get_storage_root,
    read_encrypted_batch,
    resolve_storage_path,
    write_temp_chunk,
)
from app.main import app
from app.models.auth import FacilityBackupApprover, Role, User
from app.models.facility import Facility
from app.models.governance import AuditLog
from app.models.ingestion import UploadBatch, UploadChunk
from app.schemas.uploads import UploadCompleteRequest, UploadInitRequest
from app.services import uploads as uploads_service
from app.services.audit import (
    AUDIT_ACTION_BATCH_SCRUBBED,
    AUDIT_ACTION_UPLOAD_ABORTED,
    AUDIT_ACTION_UPLOAD_COMPLETED,
    AUDIT_ACTION_UPLOAD_INIT,
)
from app.worker.celery_app import celery_app
from app.worker.tasks import process_batch
from scripts.seed_roles import seed_roles

TEST_SECRET_KEY = "synthetic-uploads-test-jwt-secret-key-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")
TEST_PII_SALT = "synthetic-uploads-test-pii-hash-salt-2026"
CeleryCallList = list[tuple[tuple[Any, ...], dict[str, Any]]]


@pytest.fixture(autouse=True)
def configure_uploads_test_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", TEST_FERNET_KEY)
    monkeypatch.setenv("PII_HASH_SALT", TEST_PII_SALT)
    monkeypatch.setenv("UPLOAD_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1024")
    monkeypatch.setenv("UPLOAD_CHUNK_SIZE_BYTES", "64")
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
def uploads_client(db_session: Session) -> Generator[TestClient, None, None]:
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


def _create_facility(db: Session, *, code: str, name: str, is_active: bool = True) -> Facility:
    facility = Facility(
        code=code,
        name=name,
        facility_type="health_centre",
        ward="Forest",
        is_pilot=True,
        is_active=is_active,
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
    is_active: bool = True,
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
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    token, _ = create_access_token(user_id=user.id, role_key=role.key, facility_id=facility_id)
    return user, {"Authorization": f"Bearer {token}"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _init_payload(
    filename: str = "report.csv",
    content_type: str = "text/csv",
    file_size_bytes: int = 10,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "original_filename": filename,
        "content_type": content_type,
        "file_size_bytes": file_size_bytes,
        **extra,
    }


def _upload_chunk(
    client: TestClient,
    headers: dict[str, str],
    batch_id: str,
    chunk_index: int,
    data: bytes,
    checksum: str | None = None,
):
    return client.put(
        f"/api/v1/uploads/{batch_id}/chunks/{chunk_index}",
        headers=headers,
        files={"chunk": ("chunk.bin", data, "application/octet-stream")},
        data={"chunk_sha256": checksum if checksum is not None else _sha256(data)},
    )


def test_storage_fernet_roundtrip_and_path_traversal_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"specimen,organism,antibiotic,result\nURINE,ECO,CIP,R\n"
    encrypted = encrypt_bytes(payload)
    assert encrypted != payload
    assert b"URINE" not in encrypted
    assert decrypt_bytes(encrypted) == payload

    with pytest.raises(StorageDecryptionError):
        decrypt_bytes(b"not-a-valid-fernet-token")

    for bad_path in (
        "../outside.enc",
        "",
        "   ",
        ".",
        str(get_storage_root()),
        str(get_storage_root() / "inside.enc"),
    ):
        with pytest.raises(StoragePathError):
            resolve_storage_path(bad_path)

    with pytest.raises(StoragePathError):
        write_temp_chunk(uuid.uuid4(), -1, b"abc")

    monkeypatch.setenv("FILE_ENCRYPTION_KEY", "not-a-valid-fernet-key")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="FILE_ENCRYPTION_KEY"):
        encrypt_bytes(payload)


def test_chunked_upload_happy_path_encryption_cleanup_audit_and_celery_stub(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facility = _create_facility(db_session, code="SYN-UPL-01", name="Upload Pilot Clinic")
    tech, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_tech", facility_id=facility.id
    )
    _, sup_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="upl_sup", facility_id=facility.id
    )

    sample_csv = (
        b"lab_no,specimen,organism,antibiotic,result,date\n"
        b"SYN-001,Urine,Escherichia coli,Ciprofloxacin,R,2026-12-20\n"
        b"SYN-002,Blood,Staphylococcus aureus,Oxacillin,S,2026-12-21\n"
    )
    chunk_size = 64
    chunks = [sample_csv[i : i + chunk_size] for i in range(0, len(sample_csv), chunk_size)]
    assert len(chunks) == 3

    init_resp = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload(
            "mbeya_weekly_amr.csv",
            "text/csv; charset=utf-8",
            len(sample_csv),
            report_type="amr_culture",
            reporting_week_start="2026-12-21",
        ),
    )
    assert init_resp.status_code == 201
    init_body = init_resp.json()
    batch_id = init_body["batch_id"]
    assert init_body["facility_id"] == str(facility.id)
    assert init_body["chunk_size_bytes"] == 64
    assert init_body["total_chunks"] == 3
    assert init_body["upload_state"] == "uploading"
    assert init_body["content_type"] == "text/csv"

    for index in (2, 0, 1, 1):
        chunk_resp = _upload_chunk(uploads_client, tech_headers, batch_id, index, chunks[index])
        assert chunk_resp.status_code == 200
        chunk_body = chunk_resp.json()
        assert chunk_body["chunk_index"] == index
        assert chunk_body["chunk_size_bytes"] == len(chunks[index])
        assert chunk_body["chunk_sha256"] == _sha256(chunks[index])
        assert chunk_body["total_chunks"] == 3

    assert chunk_body["received_chunks"] == 3
    temp_dir = build_temp_batch_dir(uuid.UUID(batch_id))
    assert temp_dir.is_dir()

    complete_resp = uploads_client.post(
        f"/api/v1/uploads/{batch_id}/complete",
        headers=tech_headers,
        json={"file_sha256": _sha256(sample_csv).upper()},
    )
    assert complete_resp.status_code == 200
    completed = complete_resp.json()
    assert completed["id"] == batch_id
    assert completed["upload_state"] == "completed"
    assert completed["status"] == "uploaded"
    assert completed["file_sha256"] == _sha256(sample_csv)
    assert completed["received_chunks"] == 3
    assert "encrypted_storage_path" not in completed

    assert not temp_dir.exists()
    db_chunks = db_session.scalars(
        select(UploadChunk).where(UploadChunk.batch_id == uuid.UUID(batch_id))
    ).all()
    assert len(db_chunks) == 3
    assert all(chunk.temp_storage_path is None for chunk in db_chunks)

    db_batch = db_session.scalar(select(UploadBatch).where(UploadBatch.id == uuid.UUID(batch_id)))
    assert db_batch is not None
    assert db_batch.encrypted_storage_path == f"{facility.id}/{batch_id}.enc"
    encrypted_disk_path = resolve_storage_path(db_batch.encrypted_storage_path)
    assert encrypted_disk_path.is_file()
    raw_disk_bytes = encrypted_disk_path.read_bytes()
    assert b"Escherichia coli" not in raw_disk_bytes
    assert b"SYN-001" not in raw_disk_bytes
    assert read_encrypted_batch(db_batch.encrypted_storage_path) == sample_csv

    assert "uploads.process_batch" in celery_app.tasks
    assert captured_celery_calls == [((batch_id,), {})]

    monkeypatch.setattr("app.worker.tasks.SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert process_batch(batch_id) == {"batch_id": batch_id, "status": "scrubbed"}
    missing_id = str(uuid.uuid4())
    assert process_batch(missing_id) == {"batch_id": missing_id, "status": "not_found"}

    audit_entries = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == batch_id)
    ).all()
    assert {entry.action for entry in audit_entries} == {
        AUDIT_ACTION_UPLOAD_INIT,
        AUDIT_ACTION_UPLOAD_COMPLETED,
        AUDIT_ACTION_BATCH_SCRUBBED,
    }
    user_entries = [entry for entry in audit_entries if entry.action != AUDIT_ACTION_BATCH_SCRUBBED]
    worker_entries = [
        entry for entry in audit_entries if entry.action == AUDIT_ACTION_BATCH_SCRUBBED
    ]
    assert all(entry.actor_user_id == tech.id for entry in user_entries)
    assert len(worker_entries) == 1 and worker_entries[0].actor_user_id is None
    assert all(entry.facility_id == facility.id for entry in audit_entries)
    serialized_metadata = json.dumps([entry.metadata_json for entry in audit_entries])
    assert "Escherichia coli" not in serialized_metadata
    assert "SYN-001" not in serialized_metadata
    assert TEST_FERNET_KEY not in serialized_metadata
    assert TEST_PII_SALT not in serialized_metadata

    allowed_samples = [
        ("report.csv", "text/csv"),
        ("report.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("report.xls", "application/vnd.ms-excel"),
        ("report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("report.pdf", "application/pdf"),
        ("slip.png", "image/png"),
        ("slip.jpg", "image/jpeg"),
        ("slip.jpeg", "image/jpeg"),
    ]
    for filename, mime in allowed_samples:
        resp = uploads_client.post(
            "/api/v1/uploads/init",
            headers=sup_headers,
            json=_init_payload(filename, mime, 16, report_type="amr_culture"),
        )
        assert resp.status_code == 201, f"Failed for {filename} ({mime}): {resp.text}"


def test_chunk_retry_idempotency_and_sha256_validation_errors(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
) -> None:
    facility = _create_facility(db_session, code="SYN-UPL-02", name="Checksum Test Clinic")
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_chk_tech", facility_id=facility.id
    )

    chunk0 = b"a" * 64
    chunk1 = b"b" * 20
    full_data = chunk0 + chunk1

    init_resp = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload("checksum_test.pdf", "application/pdf", len(full_data)),
    )
    assert init_resp.status_code == 201
    batch_id = init_resp.json()["batch_id"]

    assert (
        _upload_chunk(uploads_client, tech_headers, batch_id, 0, chunk0, "0" * 64).status_code
        == 400
    )
    assert (
        _upload_chunk(uploads_client, tech_headers, batch_id, 0, chunk0, "not-hex").status_code
        == 400
    )
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, b"").status_code == 400
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, b"x" * 65).status_code == 400
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 2, chunk1).status_code == 400
    assert _upload_chunk(uploads_client, tech_headers, batch_id, -1, chunk0).status_code == 422

    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, chunk0).status_code == 200
    assert (
        _upload_chunk(uploads_client, tech_headers, batch_id, 0, b"corrupt", "1" * 64).status_code
        == 400
    )

    # Cumulative chunk size exceeding declared file_size_bytes is rejected before writing to disk.
    oversized_chunk1 = b"c" * 30
    assert (
        _upload_chunk(uploads_client, tech_headers, batch_id, 1, oversized_chunk1).status_code
        == 400
    )
    assert not resolve_storage_path(f"tmp/{batch_id}/1").exists()

    missing_complete = uploads_client.post(
        f"/api/v1/uploads/{batch_id}/complete",
        headers=tech_headers,
        json={"file_sha256": _sha256(full_data)},
    )
    assert missing_complete.status_code == 400
    assert "Missing upload chunks" in missing_complete.json()["detail"]

    # Wrong total assembled size is rejected even when both chunks exist.
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 1, b"b" * 10).status_code == 200
    size_mismatch = uploads_client.post(
        f"/api/v1/uploads/{batch_id}/complete",
        headers=tech_headers,
        json={"file_sha256": _sha256(chunk0 + b"b" * 10)},
    )
    assert size_mismatch.status_code == 400

    # Retrying chunk 1 with the right bytes fixes it; wrong full SHA-256 still fails with 400.
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 1, chunk1).status_code == 200
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": "f" * 64},
        ).status_code
        == 400
    )
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": "short-bad-hash"},
        ).status_code
        == 400
    )

    # Tampered temp chunk on disk is caught before assembly, then restored cleanly on retry.
    chunk1_path = resolve_storage_path(f"tmp/{batch_id}/1")
    chunk1_path.write_bytes(b"z" * 20)
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(full_data)},
        ).status_code
        == 400
    )
    chunk1_path.unlink()
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(full_data)},
        ).status_code
        == 400
    )
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 1, chunk1).status_code == 200
    assert captured_celery_calls == []

    ok_complete = uploads_client.post(
        f"/api/v1/uploads/{batch_id}/complete",
        headers=tech_headers,
        json={"file_sha256": _sha256(full_data)},
    )
    assert ok_complete.status_code == 200
    assert len(captured_celery_calls) == 1

    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, chunk0).status_code == 400
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(full_data)},
        ).status_code
        == 400
    )
    assert (
        uploads_client.post(f"/api/v1/uploads/{batch_id}/abort", headers=tech_headers).status_code
        == 400
    )


def test_upload_init_validation_and_path_traversal_sanitization(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_facility = _create_facility(db_session, code="SYN-UPL-03", name="Validation Clinic")
    inactive_facility = _create_facility(
        db_session, code="SYN-UPL-04", name="Inactive Clinic", is_active=False
    )
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_val_tech", facility_id=active_facility.id
    )
    _, inactive_tech_headers = _create_user_and_headers(
        db_session,
        role_key="lab_tech",
        username="upl_inactive_fac_tech",
        facility_id=inactive_facility.id,
    )

    invalid_payloads = [
        _init_payload("script.exe", "application/x-msdownload", 10),
        _init_payload("notes.txt", "text/plain", 10),
        _init_payload("noext", "text/csv", 10),
        _init_payload("report.csv", "application/octet-stream", 10),
        _init_payload("report.png", "application/pdf", 10),
        _init_payload("report.csv", "text/csv", 10, report_type="cholera_outbreak"),
        _init_payload("report.csv", "text/csv", 10, report_type="unknown_type"),
        _init_payload("huge.csv", "text/csv", 1025),
        _init_payload("badchunk.csv", "text/csv", 100, chunk_size_bytes=65),
        _init_payload("../../", "text/csv", 10),
        _init_payload("..", "text/csv", 10),
        _init_payload(".csv", "text/csv", 10),
        _init_payload("evil\x00.csv", "text/csv", 10),
    ]
    for payload in invalid_payloads:
        resp = uploads_client.post("/api/v1/uploads/init", headers=tech_headers, json=payload)
        assert resp.status_code == 400, f"Expected 400 for {payload}, got {resp.status_code}"

    # Exceeding MAX_UPLOAD_CHUNKS is blocked to protect VPS memory/disk.
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "5000")
    get_settings.cache_clear()
    too_many_chunks = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload("many.csv", "text/csv", 2000, chunk_size_bytes=1),
    )
    assert too_many_chunks.status_code == 400

    # chunk_size_bytes is also capped by MAX_UPLOAD_BYTES when smaller than UPLOAD_CHUNK_SIZE_BYTES.
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "32")
    get_settings.cache_clear()
    oversized_chunk_cfg = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload("small.csv", "text/csv", 20, chunk_size_bytes=48),
    )
    assert oversized_chunk_cfg.status_code == 400
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1024")
    get_settings.cache_clear()

    assert (
        uploads_client.post(
            "/api/v1/uploads/init", headers=inactive_tech_headers, json=_init_payload("ok.csv")
        ).status_code
        == 400
    )

    raw_bytes = b"organism,result\nECO,R\n"
    for raw_name, expected_name in (
        ("../../etc/passwd.csv", "passwd.csv"),
        ("..\\..\\Windows\\System32\\amr_slip.csv", "amr_slip.csv"),
        (". .report.csv", "report.csv"),
    ):
        init_resp = uploads_client.post(
            "/api/v1/uploads/init",
            headers=tech_headers,
            json=_init_payload(raw_name, "text/csv", len(raw_bytes)),
        )
        assert init_resp.status_code == 201
        batch_id = init_resp.json()["batch_id"]
        assert init_resp.json()["original_filename"] == expected_name
        assert ".." not in init_resp.json()["original_filename"]
        assert "/" not in init_resp.json()["original_filename"]
        assert "\\" not in init_resp.json()["original_filename"]

        chunk_ok = _upload_chunk(uploads_client, tech_headers, batch_id, 0, raw_bytes)
        assert chunk_ok.status_code == 200
        done = uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(raw_bytes)},
        )
        assert done.status_code == 200
        db_batch = db_session.scalar(
            select(UploadBatch).where(UploadBatch.id == uuid.UUID(batch_id))
        )
        assert db_batch is not None
        assert db_batch.encrypted_storage_path == f"{active_facility.id}/{batch_id}.enc"
        assert expected_name not in db_batch.encrypted_storage_path
    assert len(captured_celery_calls) == 3


def test_upload_abort_cleans_temp_chunks_and_logs_audit(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
) -> None:
    facility = _create_facility(db_session, code="SYN-UPL-05", name="Abort Clinic")
    tech, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_abort_tech", facility_id=facility.id
    )

    init_resp = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload("cancelled.csv", "text/csv", 100),
    )
    assert init_resp.status_code == 201
    batch_id = init_resp.json()["batch_id"]

    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, b"a" * 64).status_code == 200
    temp_dir = build_temp_batch_dir(uuid.UUID(batch_id))
    assert temp_dir.is_dir()

    abort_resp = uploads_client.post(f"/api/v1/uploads/{batch_id}/abort", headers=tech_headers)
    assert abort_resp.status_code == 200
    assert abort_resp.json()["upload_state"] == "aborted"
    assert not temp_dir.exists()
    assert captured_celery_calls == []

    chunk_row = db_session.scalar(
        select(UploadChunk).where(UploadChunk.batch_id == uuid.UUID(batch_id))
    )
    assert chunk_row is not None and chunk_row.temp_storage_path is None

    audit_entries = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == batch_id)
    ).all()
    assert {entry.action for entry in audit_entries} == {
        AUDIT_ACTION_UPLOAD_INIT,
        AUDIT_ACTION_UPLOAD_ABORTED,
    }
    assert all(entry.actor_user_id == tech.id for entry in audit_entries)

    assert _upload_chunk(uploads_client, tech_headers, batch_id, 1, b"b" * 36).status_code == 400
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(b"x")},
        ).status_code
        == 400
    )
    assert (
        uploads_client.post(f"/api/v1/uploads/{batch_id}/abort", headers=tech_headers).status_code
        == 400
    )


def test_upload_rbac_and_cross_facility_isolation(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-UPL-A", name="Facility A")
    facility_b = _create_facility(db_session, code="SYN-UPL-B", name="Facility B")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="upl_rbac_admin"
    )
    _, tech_a_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_rbac_tech_a", facility_id=facility_a.id
    )
    _, tech_b_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_rbac_tech_b", facility_id=facility_b.id
    )
    sup_b, sup_b_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="upl_rbac_sup_b", facility_id=facility_b.id
    )
    _, unassigned_tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_rbac_unassigned", facility_id=None
    )

    db_session.add(
        FacilityBackupApprover(
            facility_id=facility_a.id,
            user_id=sup_b.id,
            assigned_by_user_id=admin.id,
            is_active=True,
        )
    )
    db_session.flush()

    raw_bytes = b"specimen,result\nURINE,R\n"
    init_a = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_a_headers,
        json=_init_payload("a.csv", "text/csv", len(raw_bytes)),
    )
    assert init_a.status_code == 201
    batch_a_id = init_a.json()["batch_id"]

    assert uploads_client.post("/api/v1/uploads/init", json={}).status_code == 401
    assert uploads_client.put(f"/api/v1/uploads/{batch_a_id}/chunks/0").status_code == 401
    assert uploads_client.post(f"/api/v1/uploads/{batch_a_id}/complete", json={}).status_code == 401
    assert uploads_client.post(f"/api/v1/uploads/{batch_a_id}/abort").status_code == 401
    assert uploads_client.get("/api/v1/uploads/batches").status_code == 401

    non_writer_roles = (
        "admin",
        "cmoh",
        "facility_manager",
        "city_health_staff",
        "clinician",
        "evaluator",
    )
    for role_key in non_writer_roles:
        fac_id = facility_a.id if role_key == "facility_manager" else None
        headers = (
            admin_headers
            if role_key == "admin"
            else _create_user_and_headers(
                db_session,
                role_key=role_key,
                username=f"upl_no_write_{role_key}",
                facility_id=fac_id,
            )[1]
        )
        assert (
            uploads_client.post(
                "/api/v1/uploads/init", headers=headers, json=_init_payload("x.csv")
            ).status_code
            == 403
        )
        assert _upload_chunk(uploads_client, headers, batch_a_id, 0, raw_bytes).status_code == 403
        assert (
            uploads_client.post(
                f"/api/v1/uploads/{batch_a_id}/complete",
                headers=headers,
                json={"file_sha256": _sha256(raw_bytes)},
            ).status_code
            == 403
        )
        assert (
            uploads_client.post(f"/api/v1/uploads/{batch_a_id}/abort", headers=headers).status_code
            == 403
        )
        if role_key == "clinician":
            assert uploads_client.get("/api/v1/uploads/batches", headers=headers).status_code == 403

    for other_headers in (tech_b_headers, sup_b_headers):
        assert (
            uploads_client.post(
                "/api/v1/uploads/init",
                headers=other_headers,
                json=_init_payload("cross.csv", facility_id=str(facility_a.id)),
            ).status_code
            == 403
        )
        assert (
            _upload_chunk(uploads_client, other_headers, batch_a_id, 0, raw_bytes).status_code
            == 403
        )
        assert (
            uploads_client.post(
                f"/api/v1/uploads/{batch_a_id}/complete",
                headers=other_headers,
                json={"file_sha256": _sha256(raw_bytes)},
            ).status_code
            == 403
        )
        assert (
            uploads_client.post(
                f"/api/v1/uploads/{batch_a_id}/abort", headers=other_headers
            ).status_code
            == 403
        )

    assert (
        uploads_client.post(
            "/api/v1/uploads/init", headers=unassigned_tech_headers, json=_init_payload("u.csv")
        ).status_code
        == 403
    )

    missing_id = str(uuid.uuid4())
    missing_chunk = _upload_chunk(uploads_client, tech_a_headers, missing_id, 0, raw_bytes)
    assert missing_chunk.status_code == 404
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{missing_id}/complete",
            headers=tech_a_headers,
            json={"file_sha256": _sha256(raw_bytes)},
        ).status_code
        == 404
    )
    missing_abort = uploads_client.post(
        f"/api/v1/uploads/{missing_id}/abort", headers=tech_a_headers
    )
    assert missing_abort.status_code == 404
    assert captured_celery_calls == []


def test_list_upload_batches_pagination_filters_counts_and_scoping(
    uploads_client: TestClient,
    db_session: Session,
    captured_celery_calls: CeleryCallList,
) -> None:
    facility_a = _create_facility(db_session, code="SYN-LST-A", name="List Facility A")
    facility_b = _create_facility(db_session, code="SYN-LST-B", name="List Facility B")
    facility_c = _create_facility(db_session, code="SYN-LST-C", name="List Facility C")

    admin, admin_headers = _create_user_and_headers(
        db_session, role_key="admin", username="upl_lst_admin"
    )
    _, eval_headers = _create_user_and_headers(
        db_session, role_key="evaluator", username="upl_lst_eval"
    )
    _, tech_a_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_lst_tech_a", facility_id=facility_a.id
    )
    _, tech_b_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_lst_tech_b", facility_id=facility_b.id
    )
    _, tech_c_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_lst_tech_c", facility_id=facility_c.id
    )
    _, mgr_a_headers = _create_user_and_headers(
        db_session,
        role_key="facility_manager",
        username="upl_lst_mgr_a",
        facility_id=facility_a.id,
    )
    sup_a, sup_a_headers = _create_user_and_headers(
        db_session, role_key="lab_supervisor", username="upl_lst_sup_a", facility_id=facility_a.id
    )

    now = datetime.now(UTC)
    db_session.add_all(
        [
            FacilityBackupApprover(
                facility_id=facility_b.id,
                user_id=sup_a.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=1),
                ends_at=now + timedelta(days=5),
            ),
            FacilityBackupApprover(
                facility_id=facility_c.id,
                user_id=sup_a.id,
                assigned_by_user_id=admin.id,
                is_active=True,
                starts_at=now - timedelta(days=10),
                ends_at=now - timedelta(days=1),
            ),
        ]
    )
    db_session.flush()

    empty_resp = uploads_client.get("/api/v1/uploads/batches", headers=tech_a_headers)
    assert empty_resp.status_code == 200
    assert empty_resp.json()["items"] == []
    assert empty_resp.json()["total"] == 0
    assert empty_resp.json()["total_pages"] == 1
    assert empty_resp.json()["counts"]["all"] == 0

    raw_a = b"a,b\n1,2\n"
    comp_a = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_a_headers,
        json=_init_payload("alpha_done.csv", "text/csv", len(raw_a)),
    ).json()["batch_id"]
    assert _upload_chunk(uploads_client, tech_a_headers, comp_a, 0, raw_a).status_code == 200
    assert (
        uploads_client.post(
            f"/api/v1/uploads/{comp_a}/complete",
            headers=tech_a_headers,
            json={"file_sha256": _sha256(raw_a)},
        ).status_code
        == 200
    )

    uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_a_headers,
        json=_init_payload("beta_inflight.pdf", "application/pdf", 20),
    )

    aborted_a = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_a_headers,
        json=_init_payload("gamma_cancel.png", "image/png", 20),
    ).json()["batch_id"]
    abort_a_resp = uploads_client.post(
        f"/api/v1/uploads/{aborted_a}/abort", headers=tech_a_headers
    )
    assert abort_a_resp.status_code == 200

    other_uploads = ((tech_b_headers, "fac_b_report.csv"), (tech_c_headers, "fac_c_report.csv"))
    for headers, filename in other_uploads:
        bid = uploads_client.post(
            "/api/v1/uploads/init",
            headers=headers,
            json=_init_payload(filename, "text/csv", len(raw_a)),
        ).json()["batch_id"]
        assert _upload_chunk(uploads_client, headers, bid, 0, raw_a).status_code == 200
        assert (
            uploads_client.post(
                f"/api/v1/uploads/{bid}/complete",
                headers=headers,
                json={"file_sha256": _sha256(raw_a)},
            ).status_code
            == 200
        )
    assert len(captured_celery_calls) == 3

    for headers in (tech_a_headers, mgr_a_headers):
        resp = uploads_client.get(
            "/api/v1/uploads/batches",
            headers=headers,
            params={"sort_by": "original_filename", "order": "asc", "page": 1, "limit": 2},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["total_pages"] == 2
        assert body["limit"] == 2
        expected_names = ["alpha_done.csv", "beta_inflight.pdf"]
        assert [item["original_filename"] for item in body["items"]] == expected_names
        assert body["counts"]["all"] == 3
        assert body["counts"]["uploaded"] == 1
        assert body["counts"]["uploading"] == 1
        assert body["counts"]["aborted"] == 1

        assert (
            uploads_client.get(
                "/api/v1/uploads/batches",
                headers=headers,
                params={"facility_id": str(facility_b.id)},
            ).status_code
            == 403
        )

    uploaded_only = uploads_client.get(
        "/api/v1/uploads/batches", headers=tech_a_headers, params={"status": "uploaded"}
    )
    assert uploaded_only.status_code == 200
    assert uploaded_only.json()["total"] == 1
    assert uploaded_only.json()["items"][0]["id"] == comp_a

    aborted_only = uploads_client.get(
        "/api/v1/uploads/batches", headers=tech_a_headers, params={"upload_state": "aborted"}
    )
    assert aborted_only.status_code == 200
    assert aborted_only.json()["total"] == 1
    assert aborted_only.json()["items"][0]["id"] == aborted_a

    wildcard = uploads_client.get(
        "/api/v1/uploads/batches", headers=tech_a_headers, params={"search": "%"}
    )
    assert wildcard.status_code == 200
    assert wildcard.json()["total"] == 0

    sup_list = uploads_client.get("/api/v1/uploads/batches", headers=sup_a_headers)
    assert sup_list.status_code == 200
    assert sup_list.json()["total"] == 4
    assert (
        uploads_client.get(
            "/api/v1/uploads/batches",
            headers=sup_a_headers,
            params={"facility_id": str(facility_b.id)},
        ).status_code
        == 200
    )
    assert (
        uploads_client.get(
            "/api/v1/uploads/batches",
            headers=sup_a_headers,
            params={"facility_id": str(facility_c.id)},
        ).status_code
        == 403
    )

    for headers in (admin_headers, eval_headers):
        all_resp = uploads_client.get("/api/v1/uploads/batches", headers=headers)
        assert all_resp.status_code == 200
        assert all_resp.json()["total"] >= 5
        fac_c_resp = uploads_client.get(
            "/api/v1/uploads/batches", headers=headers, params={"facility_id": str(facility_c.id)}
        )
        assert fac_c_resp.status_code == 200
        assert fac_c_resp.json()["total"] == 1

    assert (
        uploads_client.get(
            "/api/v1/uploads/batches",
            headers=admin_headers,
            params={"sort_by": "encrypted_storage_path"},
        ).status_code
        == 400
    )


def test_complete_survives_broker_outage_and_worker_skips_incomplete_batches(
    uploads_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    facility = _create_facility(db_session, code="SYN-UPL-06", name="Broker Resilience Clinic")
    _, tech_headers = _create_user_and_headers(
        db_session, role_key="lab_tech", username="upl_broker_tech", facility_id=facility.id
    )

    inflight_id = uploads_client.post(
        "/api/v1/uploads/init", headers=tech_headers, json=_init_payload("inflight.csv", "text/csv")
    ).json()["batch_id"]
    aborted_id = uploads_client.post(
        "/api/v1/uploads/init", headers=tech_headers, json=_init_payload("aborted.csv", "text/csv")
    ).json()["batch_id"]
    abort_resp = uploads_client.post(f"/api/v1/uploads/{aborted_id}/abort", headers=tech_headers)
    assert abort_resp.status_code == 200

    monkeypatch.setattr("app.worker.tasks.SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert process_batch(inflight_id) == {"batch_id": inflight_id, "status": "uploading"}
    assert process_batch(aborted_id) == {"batch_id": aborted_id, "status": "aborted"}

    def broken_delay(*args: Any, **kwargs: Any) -> None:
        raise ConnectionError("Redis broker transiently unavailable")

    monkeypatch.setattr(uploads_service.process_batch, "delay", broken_delay)

    raw_bytes = b"specimen,result\nBLOOD,S\n"
    batch_id = uploads_client.post(
        "/api/v1/uploads/init",
        headers=tech_headers,
        json=_init_payload("resilient.csv", "text/csv", len(raw_bytes)),
    ).json()["batch_id"]
    assert _upload_chunk(uploads_client, tech_headers, batch_id, 0, raw_bytes).status_code == 200

    with caplog.at_level(logging.ERROR, logger="app.services.uploads"):
        complete_resp = uploads_client.post(
            f"/api/v1/uploads/{batch_id}/complete",
            headers=tech_headers,
            json={"file_sha256": _sha256(raw_bytes)},
        )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["upload_state"] == "completed"
    assert complete_resp.json()["status"] == "uploaded"
    assert not build_temp_batch_dir(uuid.UUID(batch_id)).exists()
    assert f"batch_id={batch_id}" in caplog.text
    assert "BLOOD" not in caplog.text


def test_concurrent_complete_and_abort_serialized_by_row_lock(
    captured_celery_calls: CeleryCallList,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    raw_bytes = b"organism,antibiotic,result\nECO,CIP,R\n"
    file_sha = _sha256(raw_bytes)
    created_facility_id: uuid.UUID | None = None
    created_user_id: uuid.UUID | None = None
    batch_ids: list[uuid.UUID] = []
    encrypted_paths: list[str] = []

    setup_db = SessionLocal()
    try:
        seed_roles(setup_db)
        facility = _create_facility(
            setup_db, code=f"SYN-CON-{suffix}", name=f"Concurrency Clinic {suffix}"
        )
        user, _ = _create_user_and_headers(
            setup_db,
            role_key="lab_tech",
            username=f"upl_con_{suffix}",
            facility_id=facility.id,
        )
        setup_db.commit()
        created_facility_id = facility.id
        created_user_id = user.id

        for idx in range(2):
            init_resp = uploads_service.init_upload(
                setup_db,
                UploadInitRequest(
                    original_filename=f"con_{idx}.csv",
                    content_type="text/csv",
                    file_size_bytes=len(raw_bytes),
                ),
                current_user=user,
            )
            batch_id = init_resp.batch_id
            batch_ids.append(batch_id)
            relpath = write_temp_chunk(batch_id, 0, raw_bytes)
            setup_db.add(
                UploadChunk(
                    batch_id=batch_id,
                    chunk_index=0,
                    chunk_size_bytes=len(raw_bytes),
                    chunk_sha256=file_sha,
                    temp_storage_path=relpath,
                )
            )
            setup_db.commit()

        barrier_cc = threading.Barrier(2)

        def run_complete(target_batch_id: uuid.UUID, barrier: threading.Barrier) -> str:
            worker_db = SessionLocal()
            try:
                worker_user = worker_db.scalar(select(User).where(User.id == created_user_id))
                assert worker_user is not None
                barrier.wait(timeout=5)
                uploads_service.complete_upload(
                    worker_db,
                    target_batch_id,
                    UploadCompleteRequest(file_sha256=file_sha),
                    current_user=worker_user,
                )
                return "ok"
            except HTTPException as exc:
                return f"http_{exc.status_code}"
            finally:
                worker_db.close()

        def run_abort(target_batch_id: uuid.UUID, barrier: threading.Barrier) -> str:
            worker_db = SessionLocal()
            try:
                worker_user = worker_db.scalar(select(User).where(User.id == created_user_id))
                assert worker_user is not None
                barrier.wait(timeout=5)
                uploads_service.abort_upload(
                    worker_db, target_batch_id, current_user=worker_user
                )
                return "ok"
            except HTTPException as exc:
                return f"http_{exc.status_code}"
            finally:
                worker_db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(run_complete, batch_ids[0], barrier_cc)
            f2 = pool.submit(run_complete, batch_ids[0], barrier_cc)
            outcomes_cc = sorted([f1.result(), f2.result()])
        assert outcomes_cc == ["http_400", "ok"]

        barrier_ca = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fc = pool.submit(run_complete, batch_ids[1], barrier_ca)
            fa = pool.submit(run_abort, batch_ids[1], barrier_ca)
            outcomes_ca = sorted([fc.result(), fa.result()])
        assert outcomes_ca == ["http_400", "ok"]

        verify_db = SessionLocal()
        try:
            batch0 = verify_db.scalar(select(UploadBatch).where(UploadBatch.id == batch_ids[0]))
            batch1 = verify_db.scalar(select(UploadBatch).where(UploadBatch.id == batch_ids[1]))
            assert batch0 is not None and batch0.upload_state == "completed"
            assert batch1 is not None and batch1.upload_state in {"completed", "aborted"}
            if batch0.encrypted_storage_path:
                encrypted_paths.append(batch0.encrypted_storage_path)
            if batch1.encrypted_storage_path:
                encrypted_paths.append(batch1.encrypted_storage_path)
            assert not build_temp_batch_dir(batch_ids[0]).exists()
            assert not build_temp_batch_dir(batch_ids[1]).exists()

            completed_audits_0 = verify_db.scalars(
                select(AuditLog).where(
                    AuditLog.resource_id == str(batch_ids[0]),
                    AuditLog.action == AUDIT_ACTION_UPLOAD_COMPLETED,
                )
            ).all()
            assert len(completed_audits_0) == 1
            expected_celery = 2 if batch1.upload_state == "completed" else 1
            assert len(captured_celery_calls) == expected_celery
        finally:
            verify_db.close()
    finally:
        setup_db.close()
        for relpath in encrypted_paths:
            delete_encrypted_batch(relpath)
        cleanup_db = SessionLocal()
        try:
            if batch_ids:
                str_ids = [str(bid) for bid in batch_ids]
                cleanup_db.execute(delete(AuditLog).where(AuditLog.resource_id.in_(str_ids)))
                cleanup_db.execute(delete(UploadBatch).where(UploadBatch.id.in_(batch_ids)))
            if created_user_id is not None:
                cleanup_db.execute(delete(User).where(User.id == created_user_id))
            if created_facility_id is not None:
                cleanup_db.execute(delete(Facility).where(Facility.id == created_facility_id))
            cleanup_db.commit()
        finally:
            cleanup_db.close()
