from geoalchemy2 import Geography
from sqlalchemy.orm import configure_mappers

import app.models as models_pkg
from app.core.db import Base

EXPECTED_TABLES = {
    "roles",
    "users",
    "facility_backup_approvers",
    "facilities",
    "dhis2_sync_logs",
    "organisms",
    "antibiotics",
    "specimens",
    "upload_batches",
    "upload_chunks",
    "lab_records",
    "lab_record_edit_logs",
    "validation_issues",
    "alerts",
    "resident_messages",
    "ai_call_logs",
    "audit_logs",
    "eval_runs",
}


def test_all_18_tables_registered_and_mappers_configure() -> None:
    configure_mappers()
    assert len(models_pkg.__all__) == 18
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_facility_postgis_geography_and_auth_columns() -> None:
    facilities_cols = Base.metadata.tables["facilities"].columns
    location_type = facilities_cols["location"].type
    assert isinstance(location_type, Geography)
    assert location_type.geometry_type == "POINT"
    assert location_type.srid == 4326

    roles_cols = Base.metadata.tables["roles"].columns
    users_cols = Base.metadata.tables["users"].columns
    assert "requires_totp" in roles_cols
    assert "totp_secret_encrypted" in users_cols


def test_upload_batches_and_lab_records_privacy_and_hitl_invariants() -> None:
    batches_cols = Base.metadata.tables["upload_batches"].columns
    for col in (
        "report_type",
        "file_sha256",
        "upload_state",
        "status",
        "scrub_report_json",
        "raw_delete_after",
        "raw_deleted_at",
    ):
        assert col in batches_cols

    lab_table = Base.metadata.tables["lab_records"]
    lab_cols = lab_table.columns
    for col in (
        "lab_number_hash",
        "duplicate_fingerprint",
        "field_confidences_json",
        "source_snippet",
        "is_approved_for_dashboard",
    ):
        assert col in lab_cols

    for forbidden_pii_col in ("patient_name", "phone_number", "raw_lab_number"):
        assert forbidden_pii_col not in lab_cols

    assert lab_cols["is_approved_for_dashboard"].default.arg is False

    indexed_col_sets = {tuple(idx.columns.keys()) for idx in lab_table.indexes}
    assert ("duplicate_fingerprint",) in indexed_col_sets
    assert ("is_approved_for_dashboard",) in indexed_col_sets

    edit_cols = Base.metadata.tables["lab_record_edit_logs"].columns
    assert "before_json" in edit_cols
    assert "after_json" in edit_cols


def test_surveillance_and_governance_tables() -> None:
    alerts_cols = Base.metadata.tables["alerts"].columns
    for col in (
        "current_ci_lower",
        "current_ci_upper",
        "baseline_ci_lower",
        "baseline_ci_upper",
        "classification",
        "action_taken",
        "review_note",
    ):
        assert col in alerts_cols

    assert "resident_messages" in Base.metadata.tables

    ai_cols = Base.metadata.tables["ai_call_logs"].columns
    assert {"provider", "model", "prompt_version", "input_sha256"} <= set(ai_cols.keys())

    audit_cols = Base.metadata.tables["audit_logs"].columns
    assert {"actor_user_id", "action", "resource_type", "metadata_json"} <= set(audit_cols.keys())

    eval_cols = Base.metadata.tables["eval_runs"].columns
    assert {"field_accuracy_json", "duplicate_detection_rate", "pii_leak_count"} <= set(
        eval_cols.keys()
    )
