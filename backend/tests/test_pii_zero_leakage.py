import base64
import hashlib
import json
import logging
import re
import socket
import tempfile
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import engine
from app.core.security import hash_password
from app.core.storage import get_storage_root, resolve_storage_path, write_encrypted_batch
from app.models.auth import Role, User
from app.models.facility import Facility
from app.models.governance import AuditLog
from app.models.ingestion import UploadBatch
from app.services.audit import AUDIT_ACTION_BATCH_PARSE_FAILED, AUDIT_ACTION_BATCH_SCRUBBED
from app.services.ingestion_pipeline import process_upload_batch
from app.services.llm.factory import get_llm_provider
from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload
from app.services.llm.mock_provider import MockProvider
from app.services.parsing import parse_document
from app.services.pii import (
    LAB_HASH_TOKEN_RE,
    format_lab_hash_token,
    scrub_document,
)
from scripts import benchmark_parsing_ram
from scripts.seed_roles import seed_roles


def _resolve_synthetic_dir() -> Path:
    backend_dir = Path(__file__).resolve().parents[1]
    for candidate in (
        backend_dir / "fixtures" / "synthetic",
        backend_dir.parent / "fixtures" / "synthetic",
    ):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("Could not locate fixtures/synthetic directory.")


BACKEND_APP_DIR = Path(__file__).resolve().parents[1] / "app"
SYNTHETIC_DIR = _resolve_synthetic_dir()
REPORTS_DIR = SYNTHETIC_DIR / "reports"
GROUND_TRUTH_PATH = SYNTHETIC_DIR / "ground_truth.json"

TEST_SECRET_KEY = "synthetic-zero-leakage-jwt-secret-key-32-bytes"
TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")
TEST_PII_SALT = "synthetic-zero-leakage-pii-hash-salt-2026"

FORMAT_TO_CONTENT_TYPE: dict[str, str] = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
}

RAW_SYNTHETIC_LAB_ID_RE = re.compile(r"\bSYN-[A-Z0-9-]+\b", re.IGNORECASE)

# Generic words that appear in non-PII labels or fixture subtitles (e.g. "Jina la Mgonjwa").
NON_DISTINCTIVE_NAME_WORDS = frozenset(
    {
        "fixture",
        "mfano",
        "mgonjwa",
        "patient",
        "person",
        "sample",
        "synthetic",
        "test",
        "user",
    }
)


def _load_ground_truth() -> dict[str, Any]:
    return json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))


def _build_leakage_signatures(ground_truth: dict[str, Any]) -> dict[str, list[str]]:
    all_planted_pii: list[str] = list(ground_truth["planted_pii"])
    report_planted_values: set[str] = set()
    phone_digit_strings: set[str] = set()
    lab_id_cores: set[str] = set()
    distinctive_name_words: set[str] = set()
    distinctive_name_phrases: set[str] = set()

    for report in ground_truth["reports"]:
        for item in report["planted_pii"]:
            category = item["category"]
            value = str(item["value"]).strip()
            report_planted_values.add(value)
            if category == "phone":
                digits = re.sub(r"\D+", "", value)
                if digits:
                    phone_digit_strings.add(digits)
                if digits.startswith("255") and len(digits) == 12:
                    subscriber = digits[3:]
                    phone_digit_strings.add(subscriber)
                    phone_digit_strings.add(f"0{subscriber}")
                elif digits.startswith("0") and len(digits) == 10:
                    phone_digit_strings.add(digits[1:])
            elif category == "lab_number":
                core = re.sub(r"^SYN[-_\s]*", "", value, flags=re.IGNORECASE)
                if core:
                    lab_id_cores.add(core)
            elif category == "person":
                tokens = [token for token in re.split(r"\s+", value) if token]
                if len(tokens) >= 2:
                    distinctive_name_phrases.add(" ".join(tokens[:2]))
                    distinctive_name_phrases.add(" ".join(tokens[-2:]))
                specific_tokens = [
                    token
                    for token in tokens
                    if token.lower() not in NON_DISTINCTIVE_NAME_WORDS and len(token) >= 3
                ]
                assert specific_tokens, (
                    f"Person fixture {value!r} must have at least one distinctive name token."
                )
                distinctive_name_words.update(specific_tokens)

    assert set(all_planted_pii) == report_planted_values, (
        "Top-level ground_truth planted_pii must match per-report planted_pii entries."
    )

    return {
        "planted_pii": all_planted_pii,
        "phone_digits": sorted(phone_digit_strings),
        "lab_id_cores": sorted(lab_id_cores),
        "name_words": sorted(distinctive_name_words),
        "name_phrases": sorted(distinctive_name_phrases),
    }


def _assert_zero_pii_leakage(
    *,
    surface_name: str,
    text: str,
    signatures: dict[str, list[str]],
    forbidden_salt: str,
) -> None:
    lowered = text.lower()
    assert forbidden_salt.lower() not in lowered, (
        f"PII hash salt leaked into {surface_name}."
    )

    for pii_value in signatures["planted_pii"]:
        assert pii_value.lower() not in lowered, (
            f"Planted PII {pii_value!r} leaked into {surface_name}."
        )

    raw_lab_matches = RAW_SYNTHETIC_LAB_ID_RE.findall(text)
    assert not raw_lab_matches, (
        f"Raw synthetic lab ID(s) {raw_lab_matches!r} leaked into {surface_name}."
    )

    # Mask valid salted hash tokens so hex digests cannot trigger false-positive digit matches.
    non_hash_text = LAB_HASH_TOKEN_RE.sub("[LAB_HASH_MASKED]", text)
    ocr_digit_normalized = re.sub(r"(?<=\d)O|O(?=\d)", "0", non_hash_text, flags=re.IGNORECASE)
    non_hash_digits_only = re.sub(r"\D+", "", ocr_digit_normalized)

    for lab_core in signatures["lab_id_cores"]:
        core_pattern = r"[\s_-]*".join(re.escape(part) for part in lab_core.split("-"))
        assert re.search(core_pattern, non_hash_text, re.IGNORECASE) is None, (
            f"Lab ID core {lab_core!r} leaked into {surface_name}."
        )

    for phone_digits in signatures["phone_digits"]:
        assert phone_digits not in non_hash_text, (
            f"Phone digit sequence {phone_digits!r} leaked into {surface_name}."
        )
        assert phone_digits not in non_hash_digits_only, (
            f"Separated phone digit sequence {phone_digits!r} leaked into {surface_name}."
        )

    for phrase in signatures["name_phrases"]:
        phrase_pattern = r"\b" + r"\s*".join(re.escape(part) for part in phrase.split()) + r"\b"
        assert re.search(phrase_pattern, non_hash_text, re.IGNORECASE) is None, (
            f"Person name phrase {phrase!r} leaked into {surface_name}."
        )

    for token in signatures["name_words"]:
        assert re.search(rf"\b{re.escape(token)}\b", non_hash_text, re.IGNORECASE) is None, (
            f"Distinctive person name token {token!r} leaked into {surface_name}."
        )


def _assert_clinical_fields_preserved(
    *,
    filename: str,
    scrubbed_text: str,
    records: list[dict[str, Any]],
    salt: str,
    requires_ocr: bool,
) -> None:
    for record in records:
        assert record["facility"] in scrubbed_text, (
            f"Missing facility {record['facility']!r} in {filename}."
        )
        assert record["specimen"] in scrubbed_text, (
            f"Missing specimen {record['specimen']!r} in {filename}."
        )
        assert record["organism"] in scrubbed_text, (
            f"Missing organism {record['organism']!r} in {filename}."
        )
        assert record["antibiotic"] in scrubbed_text, (
            f"Missing antibiotic {record['antibiotic']!r} in {filename}."
        )
        assert record["specimen_date"] in scrubbed_text, (
            f"Missing specimen_date {record['specimen_date']!r} in {filename}."
        )
        result_code = str(record["result"])
        result_pattern = rf"(?<![A-Za-z0-9]){re.escape(result_code)}(?![A-Za-z0-9])"
        assert re.search(result_pattern, scrubbed_text), (
            f"Missing result {result_code!r} in {filename}."
        )
        expected_hash_token = format_lab_hash_token(record["lab_number_synthetic"], salt)
        assert expected_hash_token in scrubbed_text, (
            f"Missing salted lab hash token for record in {filename}."
        )
        if not requires_ocr:
            assert record["age_group"] in scrubbed_text, (
                f"Missing age_group {record['age_group']!r} in {filename}."
            )
            sex_code = str(record["sex"])
            sex_pattern = rf"(?<![A-Za-z0-9]){re.escape(sex_code)}(?![A-Za-z0-9])"
            assert re.search(sex_pattern, scrubbed_text), (
                f"Missing sex {sex_code!r} in {filename}."
            )
            assert record["patient_setting"] in scrubbed_text, (
                f"Missing patient_setting {record['patient_setting']!r} in {filename}."
            )
    assert len(LAB_HASH_TOKEN_RE.findall(scrubbed_text)) == len(records), (
        f"Unexpected salted lab hash token count in {filename}."
    )


@pytest.fixture(autouse=True)
def configure_zero_leakage_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[None, None, None]:
    monkeypatch.setenv("SECRET_KEY", TEST_SECRET_KEY)
    monkeypatch.setenv("FILE_ENCRYPTION_KEY", TEST_FERNET_KEY)
    monkeypatch.setenv("PII_HASH_SALT", TEST_PII_SALT)
    monkeypatch.setenv("UPLOAD_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LLM_MODEL", "gpt-6")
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


def _create_facility_and_tech(db: Session) -> tuple[Facility, User]:
    facility = Facility(
        code="SYN-ZPL-01",
        name="Zero Leakage Verification Clinic",
        facility_type="health_centre",
        ward="Iyunga",
        is_pilot=True,
        is_active=True,
    )
    db.add(facility)
    db.flush()

    role = db.scalar(select(Role).where(Role.key == "lab_tech"))
    assert role is not None
    user = User(
        username="zero_leakage_tech",
        email="zero_leakage_tech@example.org",
        full_name="Synthetic Verification Tech",
        password_hash=hash_password("SyntheticPassword123!"),
        role_id=role.id,
        facility_id=facility.id,
        totp_enabled=False,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return facility, user


def _snapshot_directory_files(directory: Path) -> set[Path]:
    return {
        path
        for path in directory.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def test_end_to_end_zero_pii_leakage_across_all_seven_synthetic_reports(
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ground_truth = _load_ground_truth()
    assert len(ground_truth["reports"]) == 7
    assert len(ground_truth["planted_pii"]) == 42
    signatures = _build_leakage_signatures(ground_truth)

    isolated_temp_dir = tmp_path / "proc_tmp"
    isolated_temp_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TMPDIR", str(isolated_temp_dir))
    monkeypatch.setenv("TEMP", str(isolated_temp_dir))
    monkeypatch.setenv("TMP", str(isolated_temp_dir))
    monkeypatch.setattr(tempfile, "tempdir", str(isolated_temp_dir))

    app_files_before = _snapshot_directory_files(BACKEND_APP_DIR)
    facility, uploader = _create_facility_and_tech(db_session)

    provider = get_llm_provider()
    assert isinstance(provider, MockProvider)
    captured_llm_payloads: list[tuple[str, str]] = []
    original_extract = provider.extract_lab_records

    def spying_extract_lab_records(
        scrubbed_text: str,
        report_type: str = "amr_culture",
    ):
        captured_llm_payloads.append((scrubbed_text, report_type))
        return original_extract(scrubbed_text, report_type=report_type)

    monkeypatch.setattr(provider, "extract_lab_records", spying_extract_lab_records)

    processed_batch_ids: list[uuid.UUID] = []
    with caplog.at_level(logging.DEBUG):
        for report in ground_truth["reports"]:
            filename = str(report["filename"])
            file_format = str(report["format"])
            content_type = FORMAT_TO_CONTENT_TYPE[file_format]
            raw_bytes = (REPORTS_DIR / filename).read_bytes()

            batch_id = uuid.uuid4()
            encrypted_storage_path = write_encrypted_batch(facility.id, batch_id, raw_bytes)
            encrypted_bytes = resolve_storage_path(encrypted_storage_path).read_bytes()
            for pii_value in signatures["planted_pii"]:
                assert pii_value.encode("utf-8") not in encrypted_bytes, (
                    f"Raw planted PII {pii_value!r} found unencrypted on disk for {filename}."
                )

            batch = UploadBatch(
                id=batch_id,
                facility_id=facility.id,
                uploaded_by_user_id=uploader.id,
                report_type="amr_culture",
                original_filename=filename,
                content_type=content_type,
                file_size_bytes=len(raw_bytes),
                file_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                encrypted_storage_path=encrypted_storage_path,
                total_chunks=1,
                upload_state="completed",
                status="uploaded",
            )
            db_session.add(batch)
            db_session.commit()
            processed_batch_ids.append(batch_id)

            pipeline_result = process_upload_batch(db_session, batch_id)
            assert pipeline_result == {"batch_id": str(batch_id), "status": "scrubbed"}

            db_session.refresh(batch)
            assert batch.upload_state == "completed"
            assert batch.status == "scrubbed"
            assert batch.scrubbed_text is not None
            assert batch.scrub_report_json is not None
            assert assert_text_only_payload(batch.scrubbed_text) == batch.scrubbed_text

            with monkeypatch.context() as llm_ctx:
                def _forbid_network(*_args: object, **_kwargs: object) -> None:
                    raise AssertionError("MockProvider must never open external sockets.")

                llm_ctx.setattr(socket, "create_connection", _forbid_network)
                llm_ctx.setattr(socket.socket, "connect", _forbid_network)
                extraction = provider.extract_lab_records(
                    batch.scrubbed_text,
                    report_type=batch.report_type,
                )

            captured_payload, captured_report_type = captured_llm_payloads[-1]
            assert captured_report_type == "amr_culture"
            assert captured_payload == batch.scrubbed_text
            assert assert_text_only_payload(captured_payload) == batch.scrubbed_text
            assert extraction.provider == "mock"
            assert extraction.input_sha256 == hashlib.sha256(
                batch.scrubbed_text.encode("utf-8")
            ).hexdigest()

            audit_logs = db_session.scalars(
                select(AuditLog).where(AuditLog.resource_id == str(batch_id))
            ).all()
            assert any(log.action == AUDIT_ACTION_BATCH_SCRUBBED for log in audit_logs)

            scrub_report_json = json.dumps(batch.scrub_report_json, sort_keys=True)
            audit_metadata_json = json.dumps(
                [log.metadata_json for log in audit_logs], sort_keys=True
            )

            surfaces = {
                f"{filename}:upload_batches.scrubbed_text": batch.scrubbed_text,
                f"{filename}:upload_batches.scrub_report_json": scrub_report_json,
                f"{filename}:audit_logs.metadata_json": audit_metadata_json,
                f"{filename}:MockProvider.extract_lab_records_payload": captured_payload,
                f"{filename}:MockProvider.extraction_result": extraction.model_dump_json(),
            }
            for surface_name, content in surfaces.items():
                _assert_zero_pii_leakage(
                    surface_name=surface_name,
                    text=content,
                    signatures=signatures,
                    forbidden_salt=TEST_PII_SALT,
                )

            _assert_clinical_fields_preserved(
                filename=filename,
                scrubbed_text=batch.scrubbed_text,
                records=report["records"],
                salt=TEST_PII_SALT,
                requires_ocr=bool(report["requires_ocr"]),
            )

            expected_record_count = len(report["records"])
            assert batch.scrub_report_json["ocr_used"] is bool(report["requires_ocr"])
            assert batch.scrub_report_json["error_code"] is None
            assert batch.scrub_report_json["error_message"] is None
            assert batch.scrub_report_json["lab_hashes_generated"] == expected_record_count
            redaction_counts = batch.scrub_report_json["redaction_counts"]
            assert redaction_counts["person"] >= expected_record_count
            assert redaction_counts["phone"] >= expected_record_count
            assert redaction_counts["lab_number"] == expected_record_count

            if filename == "en_culture_slips.docx":
                duplicate_token = format_lab_hash_token("SYN-RUA-2026-201", TEST_PII_SALT)
                distinct_token = format_lab_hash_token("SYN-RUA-2026-202", TEST_PII_SALT)
                assert duplicate_token != distinct_token
                assert LAB_HASH_TOKEN_RE.fullmatch(duplicate_token) is not None
                assert batch.scrubbed_text.count(duplicate_token) == 2
                assert batch.scrubbed_text.count(distinct_token) == 1
                assert "SYN-RUA-2026-201" not in batch.scrubbed_text
                assert "SYN-RUA-2026-202" not in batch.scrubbed_text

    _assert_zero_pii_leakage(
        surface_name="application_logs",
        text=caplog.text,
        signatures=signatures,
        forbidden_salt=TEST_PII_SALT,
    )

    assert len(captured_llm_payloads) == 7
    assert len(processed_batch_ids) == 7

    storage_files = [path for path in get_storage_root().rglob("*") if path.is_file()]
    assert len(storage_files) == 7
    assert all(path.suffix == ".enc" for path in storage_files)

    leftover_temp_files = [path for path in isolated_temp_dir.rglob("*") if path.is_file()]
    assert leftover_temp_files == [], (
        f"Plaintext temporary files left behind: {leftover_temp_files}"
    )

    app_files_after = _snapshot_directory_files(BACKEND_APP_DIR)
    assert app_files_after == app_files_before


def test_parse_ocr_scrub_and_mock_llm_make_zero_network_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ground_truth = _load_ground_truth()
    provider = get_llm_provider()
    assert isinstance(provider, MockProvider)

    def _forbid_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError(
            "Parsing, OCR, scrubbing, and MockProvider must stay strictly offline."
        )

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(socket.socket, "connect", _forbid_network)

    for report in ground_truth["reports"]:
        filename = str(report["filename"])
        raw_bytes = (REPORTS_DIR / filename).read_bytes()
        parsed = parse_document(
            raw_bytes,
            filename=filename,
            content_type=FORMAT_TO_CONTENT_TYPE[str(report["format"])],
        )
        scrubbed = scrub_document(parsed, salt=TEST_PII_SALT)
        validated = assert_text_only_payload(scrubbed.scrubbed_text)
        extraction = provider.extract_lab_records(validated, report_type="amr_culture")
        assert extraction.provider == "mock"
        assert len(extraction.records) >= 1


def test_mock_provider_rejects_raw_binary_encrypted_and_data_uri_fixtures() -> None:
    provider = get_llm_provider()
    assert isinstance(provider, MockProvider)
    fernet = Fernet(TEST_FERNET_KEY.encode("utf-8"))

    for filename in (
        "en_weekly_table.csv",
        "sw_weekly_table.xlsx",
        "en_culture_slips.docx",
        "en_digital_report.pdf",
        "sw_scanned_report.pdf",
        "en_scanned_slip.png",
        "sw_phone_photo_slip.jpg",
    ):
        raw_bytes = (REPORTS_DIR / filename).read_bytes()
        with pytest.raises(TextOnlyPayloadError):
            provider.extract_lab_records(raw_bytes)  # type: ignore[arg-type]

        encrypted_bytes = fernet.encrypt(raw_bytes)
        with pytest.raises(TextOnlyPayloadError):
            provider.extract_lab_records(encrypted_bytes)  # type: ignore[arg-type]

    png_b64 = base64.b64encode((REPORTS_DIR / "en_scanned_slip.png").read_bytes()).decode("ascii")
    with pytest.raises(TextOnlyPayloadError):
        provider.extract_lab_records(f"data:image/png;base64,{png_b64}")

    pdf_b64 = base64.b64encode((REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()).decode("ascii")
    with pytest.raises(TextOnlyPayloadError):
        provider.extract_lab_records(f"data:application/pdf;base64,{pdf_b64}")


def test_failed_batch_with_pii_filename_and_corrupted_payload_leaks_zero_pii(
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ground_truth = _load_ground_truth()
    signatures = _build_leakage_signatures(ground_truth)
    facility, uploader = _create_facility_and_tech(db_session)

    corrupted_payload = (
        b"%PDF-1.7\nCORRUPT Test Patient Alpha +255700000101 SYN-MZRH-2026-001 "
        b"Mgonjwa Jaribio Tano\n%%EOF"
    )
    batch_id = uuid.uuid4()
    encrypted_storage_path = write_encrypted_batch(facility.id, batch_id, corrupted_payload)

    batch = UploadBatch(
        id=batch_id,
        facility_id=facility.id,
        uploaded_by_user_id=uploader.id,
        report_type="amr_culture",
        original_filename="Test_Patient_Alpha_0700000102_SYN-MZRH-2026-001.pdf",
        content_type="application/pdf",
        file_size_bytes=len(corrupted_payload),
        file_sha256=hashlib.sha256(corrupted_payload).hexdigest(),
        encrypted_storage_path=encrypted_storage_path,
        total_chunks=1,
        upload_state="completed",
        status="uploaded",
    )
    db_session.add(batch)
    db_session.commit()

    with caplog.at_level(logging.DEBUG):
        result = process_upload_batch(db_session, batch_id)

    assert result == {"batch_id": str(batch_id), "status": "failed"}
    db_session.refresh(batch)
    assert batch.upload_state == "failed"
    assert batch.scrubbed_text is None
    assert batch.scrub_report_json is not None
    assert batch.scrub_report_json["error_code"] == "corrupted_file"

    audit_logs = db_session.scalars(
        select(AuditLog).where(AuditLog.resource_id == str(batch_id))
    ).all()
    assert any(log.action == AUDIT_ACTION_BATCH_PARSE_FAILED for log in audit_logs)

    for surface_name, content in {
        "failed_batch.scrub_report_json": json.dumps(batch.scrub_report_json, sort_keys=True),
        "failed_batch.audit_logs": json.dumps(
            [log.metadata_json for log in audit_logs], sort_keys=True
        ),
        "failed_batch.application_logs": caplog.text,
    }.items():
        _assert_zero_pii_leakage(
            surface_name=surface_name,
            text=content,
            signatures=signatures,
            forbidden_salt=TEST_PII_SALT,
        )


def test_benchmark_script_runs_all_seven_reports_without_pii_and_enforces_ram_cap(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ground_truth = _load_ground_truth()
    signatures = _build_leakage_signatures(ground_truth)

    isolated_csv_result = benchmark_parsing_ram._benchmark_single_report_isolated(
        REPORTS_DIR / "en_weekly_table.csv",
        file_format="csv",
    )
    assert isolated_csv_result.parser_used == "csv"
    assert isolated_csv_result.peak_rss_mb > 0
    assert isolated_csv_result.total_redactions == 12

    exit_code = benchmark_parsing_ram.main(["--mode", "sequential", "--max-peak-mb", "4096"])
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert "Budget check (--max-peak-mb=4096.0 MB): PASS" in captured.out
    assert "Reports processed: 7" in captured.out
    assert "Overall peak RSS (worker + OCR child): 0.00 MB" not in captured.out

    for report in ground_truth["reports"]:
        assert report["filename"] in captured.out

    _assert_zero_pii_leakage(
        surface_name="benchmark_stdout",
        text=captured.out,
        signatures=signatures,
        forbidden_salt=benchmark_parsing_ram.BENCHMARK_SYNTHETIC_SALT,
    )

    fake_over_budget_summary = {
        "mode": "isolated",
        "report_count": 1,
        "vps_total_ram_mb": 8192.0,
        "overall_peak_rss_mb": 512.0,
        "vps_ram_utilization_pct": 6.25,
        "vps_headroom_mb": 7680.0,
        "total_duration_ms": 10.0,
        "total_wall_ms": 10.0,
        "reports": [
            {
                "filename": "en_weekly_table.csv",
                "file_format": "csv",
                "size_kb": 0.65,
                "parser_used": "csv",
                "ocr_engine": None,
                "duration_ms": 10.0,
                "self_peak_rss_mb": 512.0,
                "child_peak_rss_mb": 0.0,
                "peak_rss_mb": 512.0,
                "total_redactions": 12,
                "lab_hashes_generated": 4,
                "redaction_counts": {
                    "person": 4,
                    "phone": 4,
                    "lab_number": 4,
                    "email": 0,
                    "id_number": 0,
                    "address": 0,
                },
            }
        ],
    }
    monkeypatch.setattr(
        benchmark_parsing_ram,
        "run_benchmark",
        lambda **_kwargs: fake_over_budget_summary,
    )
    fail_code = benchmark_parsing_ram.main(["--max-peak-mb", "256"])
    fail_captured = capsys.readouterr()
    assert fail_code == 1
    assert "Budget check (--max-peak-mb=256.0 MB): FAIL" in fail_captured.out

    json_code = benchmark_parsing_ram.main(["--json", "--max-peak-mb", "1024"])
    json_captured = capsys.readouterr()
    assert json_code == 0
    parsed_json = json.loads(json_captured.out)
    assert parsed_json["overall_peak_rss_mb"] == 512.0
    _assert_zero_pii_leakage(
        surface_name="benchmark_json_stdout",
        text=json_captured.out,
        signatures=signatures,
        forbidden_salt=benchmark_parsing_ram.BENCHMARK_SYNTHETIC_SALT,
    )

    for invalid_threshold in ("0", "-5", "NaN", "inf", "-inf"):
        with pytest.raises(SystemExit) as exc_info:
            benchmark_parsing_ram.main(["--max-peak-mb", invalid_threshold])
        assert exc_info.value.code == 2


def test_leakage_detector_catches_planted_pii_fragments_phones_ids_and_salt() -> None:
    ground_truth = _load_ground_truth()
    signatures = _build_leakage_signatures(ground_truth)

    leaking_samples = [
        "Patient: Test Patient Alpha",
        "Fragment leak: November",
        "Swahili fragment: Jaribio",
        "Merged OCR name phrase: MgonjwaJaribio",
        "Spaced phone: +255 700 000 101",
        "OCR letter-O phone: +255 7O0 000 101",
        "Raw lab ref: SYN-RUA-2026-201",
        "Prefix-mangled lab ref: 5YN-RUA-2026-201",
        f"Exposed salt: {TEST_PII_SALT}",
    ]
    for sample in leaking_samples:
        with pytest.raises(AssertionError):
            _assert_zero_pii_leakage(
                surface_name="negative_probe",
                text=sample,
                signatures=signatures,
                forbidden_salt=TEST_PII_SALT,
            )
