import csv
import hashlib
import io
import json
import socket
from datetime import date
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook

from app.core.config import get_settings
from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload
from app.services.parsing import (
    ParsedDocument,
    ParsedRow,
    parse_csv,
    parse_document,
    parse_docx,
    parse_xls,
    parse_xlsx,
)
from app.services.pii import (
    DEFAULT_PLACEHOLDER_PII_SALT,
    LAB_HASH_TOKEN_RE,
    PII_CATEGORY_ORDER,
    REDACTED_ADDRESS_TOKEN,
    REDACTED_EMAIL_TOKEN,
    REDACTED_ID_TOKEN,
    REDACTED_PERSON_TOKEN,
    REDACTED_PHONE_TOKEN,
    SCRUB_REPORT_SCHEMA_VERSION,
    format_lab_hash_token,
    hash_lab_identifier,
    patterns,
    scrub_document,
    scrub_text,
)
from app.services.pii.scrubber import _resolve_pii_canonical_field
from tests.test_parsers import _build_synthetic_biff8_xls

TEST_SALT = "synthetic-pii-test-salt-2026"


def _resolve_fixtures_dir() -> Path:
    backend_dir = Path(__file__).resolve().parents[1]
    for candidate in (backend_dir / "fixtures", backend_dir.parent / "fixtures"):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("Could not locate fixtures directory.")


FIXTURES_DIR = _resolve_fixtures_dir()
SYNTHETIC_DIR = FIXTURES_DIR / "synthetic"
REPORTS_DIR = SYNTHETIC_DIR / "reports"
GROUND_TRUTH_PATH = SYNTHETIC_DIR / "ground_truth.json"
FACILITIES_CSV_PATH = FIXTURES_DIR / "facilities" / "mbeya_facilities_synthetic.csv"


def _assert_valid_scrub_report_schema(
    report: dict,
    *,
    expected_parser: str,
    expected_ocr_used: bool,
    forbidden_values: list[str],
) -> None:
    expected_keys = {
        "schema_version",
        "parser_used",
        "ocr_used",
        "ocr_engine",
        "page_count",
        "row_count",
        "char_count",
        "redaction_counts",
        "total_redactions",
        "lab_hashes_generated",
        "duration_ms",
        "completed_at",
        "error_code",
        "error_message",
    }
    assert set(report.keys()) == expected_keys
    assert report["schema_version"] == SCRUB_REPORT_SCHEMA_VERSION
    assert report["parser_used"] == expected_parser
    assert report["ocr_used"] is expected_ocr_used
    assert isinstance(report["page_count"], int) and report["page_count"] >= 1
    assert isinstance(report["row_count"], int) and report["row_count"] >= 0
    assert isinstance(report["char_count"], int) and report["char_count"] > 0
    assert set(report["redaction_counts"].keys()) == set(PII_CATEGORY_ORDER)
    assert report["total_redactions"] == sum(report["redaction_counts"].values())
    assert report["lab_hashes_generated"] == report["redaction_counts"]["lab_number"]
    assert isinstance(report["duration_ms"], int) and report["duration_ms"] >= 0
    assert isinstance(report["completed_at"], str) and report["completed_at"].endswith("Z")
    assert report["error_code"] is None
    assert report["error_message"] is None

    serialized = json.dumps(report).lower()
    for secret in forbidden_values:
        assert secret.lower() not in serialized


def test_hash_lab_identifier_normalization_consistency_and_salt_sensitivity() -> None:
    expected_digest = hashlib.sha256(f"{TEST_SALT}:SYN-RUA-2026-201".encode("utf-8")).hexdigest()

    digest = hash_lab_identifier("SYN-RUA-2026-201", TEST_SALT)
    assert digest == expected_digest
    assert len(digest) == 64
    assert digest == digest.lower()

    assert hash_lab_identifier("  syn-rua-2026-201  ", TEST_SALT) == expected_digest
    assert hash_lab_identifier("Syn-Rua-2026-201", TEST_SALT) == expected_digest

    token = format_lab_hash_token("SYN-RUA-2026-201", TEST_SALT)
    assert token == f"[LAB_HASH:{expected_digest}]"
    assert LAB_HASH_TOKEN_RE.fullmatch(token) is not None

    other_digest = hash_lab_identifier("SYN-RUA-2026-201", "different-synthetic-salt")
    assert other_digest != expected_digest


def test_hash_lab_identifier_rejects_invalid_inputs_without_leaking_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for bad_id in ("", "   ", "\t\n"):
        with pytest.raises(ValueError, match="cannot be empty"):
            hash_lab_identifier(bad_id, TEST_SALT)

    with pytest.raises(ValueError, match="non-empty string"):
        hash_lab_identifier(None, TEST_SALT)  # type: ignore[arg-type]

    for bad_salt in ("", "   ", DEFAULT_PLACEHOLDER_PII_SALT, "change_me_local_placeholder"):
        with pytest.raises(ValueError, match="PII_HASH_SALT") as exc_info:
            hash_lab_identifier("SYN-RUA-2026-201", bad_salt)
        assert "SYN-RUA-2026-201" not in str(exc_info.value)
        if bad_salt.strip():
            assert bad_salt not in str(exc_info.value)

    monkeypatch.setenv("PII_HASH_SALT", "env-configured-synthetic-salt")
    get_settings.cache_clear()
    try:
        from_env = hash_lab_identifier("SYN-RUA-2026-201")
        assert from_env == hash_lab_identifier("SYN-RUA-2026-201", "env-configured-synthetic-salt")
    finally:
        get_settings.cache_clear()

    monkeypatch.setenv("PII_HASH_SALT", DEFAULT_PLACEHOLDER_PII_SALT)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="PII_HASH_SALT"):
            scrub_text("Facility: Uyole Health Centre")
    finally:
        get_settings.cache_clear()


def test_scrub_all_seven_synthetic_fixtures_zero_pii_leakage_and_clinical_preservation() -> None:
    gt = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    all_planted_pii: list[str] = gt["planted_pii"]
    assert len(all_planted_pii) == 42

    expected_dup_token = format_lab_hash_token("SYN-RUA-2026-201", TEST_SALT)

    for report in gt["reports"]:
        path = REPORTS_DIR / report["filename"]
        parsed = parse_document(path.read_bytes(), filename=path.name)
        result = scrub_document(parsed, salt=TEST_SALT)

        assert assert_text_only_payload(result.scrubbed_text) == result.scrubbed_text
        _assert_valid_scrub_report_schema(
            result.scrub_report,
            expected_parser=parsed.parser_used,
            expected_ocr_used=parsed.ocr_used,
            forbidden_values=[*all_planted_pii, TEST_SALT, report["filename"]],
        )

        scrubbed_lower = result.scrubbed_text.lower()
        for pii_value in all_planted_pii:
            assert pii_value.lower() not in scrubbed_lower, (
                f"Leaked planted PII {pii_value!r} in {report['filename']}"
            )

        for record in report["records"]:
            assert record["facility"] in result.scrubbed_text
            assert record["specimen"] in result.scrubbed_text
            assert record["organism"] in result.scrubbed_text
            assert record["antibiotic"] in result.scrubbed_text
            assert record["specimen_date"] in result.scrubbed_text
            expected_token = format_lab_hash_token(record["lab_number_synthetic"], TEST_SALT)
            assert expected_token in result.scrubbed_text

        expected_record_count = len(report["records"])
        assert result.redaction_counts["person"] >= expected_record_count
        assert result.redaction_counts["phone"] >= expected_record_count
        assert result.redaction_counts["lab_number"] == expected_record_count
        assert result.lab_hashes_generated == expected_record_count

        if report["filename"] == "en_culture_slips.docx":
            assert result.scrubbed_text.count(expected_dup_token) == 2


def test_label_anchored_en_and_sw_redaction_and_ocr_noise_handling() -> None:
    sample_text = "\n".join(
        [
            "Facility Name: Mbeya Zonal Referral Hospital",
            "Jina la Kituo: Kituo cha Afya Uyole",
            "] Jina la Mgonjwa: Asha Bakari Mwakasege",
            "Patient Name. Kelvin Mwakalukwa | Phone: +255 712 345 678",
            "Simu: +255600000701 }",
            "Tel.: (0712) 345-678",
            ") Namba ya Maabara: SYN-MRRH-2026-601",
            "Lab No.: SYN-RUA-2026-201 | Specimen Date: 2026-12-11",
            "Lab #MRRH-2026-778",
            "Namba ya Faili: FL-2026-0892",
            "Email: patient.sample@example.co.tz",
            "Barua pepe: mgonjwa.jaribio@clinic.go.tz",
            "NIDA: 19900101-12345-00001-23",
            "Namba ya NHIF: NHIF-01-987654",
            "Kitambulisho: TZ-55667788",
            "Address: Plot 14, Forest Area, Mbeya",
            "Makazi: Mtaa wa Sokomatola, Nyumba 12",
            "Anuani: S.L.P. 419, Mbeya",
            "Jina la Mgonjwa Neema Mwakipesile",
            "Facility: Igawilo Health Centre, Patient: Baraka Mwakyusa",
            "Organism: Escherichia coli | Antibiotic: Ciprofloxacin | Result: R",
            "Specimen: Wound swab | Sampuli: Mkojo | Hali ya Mgonjwa: outpatient",
            "Mazingira ya Mgonjwa: inpatient | Patient Setting: outpatient",
        ]
    )

    result = scrub_text(sample_text, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    for leaked in (
        "Asha Bakari Mwakasege",
        "Kelvin Mwakalukwa",
        "+255 712 345 678",
        "+255600000701",
        "(0712) 345-678",
        "SYN-MRRH-2026-601",
        "SYN-RUA-2026-201",
        "MRRH-2026-778",
        "FL-2026-0892",
        "patient.sample@example.co.tz",
        "mgonjwa.jaribio@clinic.go.tz",
        "19900101-12345-00001-23",
        "NHIF-01-987654",
        "TZ-55667788",
        "Plot 14, Forest Area",
        "Mtaa wa Sokomatola",
        "S.L.P. 419",
        "Neema Mwakipesile",
        "Baraka Mwakyusa",
    ):
        assert leaked not in scrubbed

    assert format_lab_hash_token("SYN-MRRH-2026-601", TEST_SALT) in scrubbed
    assert format_lab_hash_token("SYN-RUA-2026-201", TEST_SALT) in scrubbed
    assert format_lab_hash_token("MRRH-2026-778", TEST_SALT) in scrubbed
    assert format_lab_hash_token("FL-2026-0892", TEST_SALT) in scrubbed

    for clinical_value in (
        "Facility Name: Mbeya Zonal Referral Hospital",
        "Jina la Kituo: Kituo cha Afya Uyole",
        "Specimen Date: 2026-12-11",
        "Organism: Escherichia coli",
        "Antibiotic: Ciprofloxacin",
        "Result: R",
        "Specimen: Wound swab",
        "Sampuli: Mkojo",
        "Hali ya Mgonjwa: outpatient",
        "Mazingira ya Mgonjwa: inpatient",
        "Patient Setting: outpatient",
        "Facility: Igawilo Health Centre",
    ):
        assert clinical_value in scrubbed

    assert result.redaction_counts["person"] == 4
    assert result.redaction_counts["phone"] == 3
    assert result.redaction_counts["lab_number"] == 4
    assert result.redaction_counts["email"] == 2
    assert result.redaction_counts["id_number"] == 3
    assert result.redaction_counts["address"] == 3


def test_unlabelled_tanzanian_phones_ids_emails_addresses_and_names() -> None:
    phone_variants = [
        "+255700000101",
        "+255 712 345 678",
        "+255-682-123-456",
        "+255.754.123.456",
        "+255 (0) 712 345 678",
        "00255 712 345 678",
        "00255 (0) 712 345 678",
        "255682123456",
        "0700000102",
        "0600000104",
        "0712 345 678",
        "0712-345-678",
        "(0712) 345 678",
        "0655.123.456",
        "+255 25 250 1234",
    ]
    raw_lines = [
        *(f"Contact note {idx}: {phone}" for idx, phone in enumerate(phone_variants, start=1)),
        "Unlabelled email: patient.zero@mbeya-test.tz",
        "Unlabelled NIDA compact: 19880512123450000199",
        "Unlabelled NIDA dashed: 19920304-54321-00002-11",
        "Unlabelled NHIF card: NHIF-01-445566",
        "Unlabelled box: P.O. Box 772, Mbeya",
        "Unlabelled sw box: S.L.P. 901, Uyole",
        "Unlabelled lab ref: SYN-UYO-2026-888 and LAB-2026-00912",
        "Mr. Baraka Mwakalukwa Urine Escherichia coli",
        "Bi. Asha Bakari Damu Klebsiella pneumoniae",
        "Juma Hassan Mwakasege | Urine | Escherichia coli | Ciprofloxacin | R | 2026-12-10",
        "Synthetic Mbeya Health Centre 07",
        "2026-12-08",
        "Dates 07/12/2026 and 07-12-2026 and age 0-4, 5-14, 15-49, 50+",
    ]

    result = scrub_text("\n".join(raw_lines), salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    for phone in phone_variants:
        assert phone not in scrubbed
    assert result.redaction_counts["phone"] == len(phone_variants)

    for removed in (
        "patient.zero@mbeya-test.tz",
        "19880512123450000199",
        "19920304-54321-00002-11",
        "NHIF-01-445566",
        "P.O. Box 772",
        "S.L.P. 901",
        "SYN-UYO-2026-888",
        "LAB-2026-00912",
        "Baraka Mwakalukwa",
        "Asha Bakari",
        "Juma Hassan Mwakasege",
    ):
        assert removed not in scrubbed

    assert format_lab_hash_token("SYN-UYO-2026-888", TEST_SALT) in scrubbed
    assert format_lab_hash_token("LAB-2026-00912", TEST_SALT) in scrubbed
    assert REDACTED_EMAIL_TOKEN in scrubbed
    assert REDACTED_ID_TOKEN in scrubbed
    assert REDACTED_ADDRESS_TOKEN in scrubbed
    assert REDACTED_PERSON_TOKEN in scrubbed
    assert REDACTED_PHONE_TOKEN in scrubbed

    # Clinical terms, Mbeya facilities, dates, and cross-line digits must remain intact.
    assert "Synthetic Mbeya Health Centre 07\n2026-12-08" in scrubbed
    assert "Dates 07/12/2026 and 07-12-2026 and age 0-4, 5-14, 15-49, 50+" in scrubbed
    assert "Urine" in scrubbed
    assert "Damu" in scrubbed
    assert "Escherichia coli" in scrubbed
    assert "Klebsiella pneumoniae" in scrubbed
    assert "Ciprofloxacin" in scrubbed


def test_all_mbeya_facilities_and_clinical_terms_are_never_over_redacted() -> None:
    with FACILITIES_CSV_PATH.open("r", encoding="utf-8") as handle:
        facility_names = [row["name"] for row in csv.DictReader(handle)]

    lines = [
        *(f"Facility: {name}" for name in facility_names),
        "Organism: Escherichia coli | Klebsiella pneumoniae | Staphylococcus aureus",
        "Organism: Pseudomonas aeruginosa | Proteus mirabilis | Enterococcus faecalis",
        "Organism: Acinetobacter baumannii | Salmonella Typhi | Streptococcus pneumoniae",
        "Antibiotic: Ciprofloxacin | Ceftriaxone | Cefoxitin | Gentamicin | Meropenem",
        "Antibiotic: Amoxicillin-Clavulanate | Nitrofurantoin | Vancomycin | Erythromycin",
        "Specimen: Urine | Blood | Wound swab | Sputum | Mkojo | Damu | Kidonda | Usaha",
    ]
    result = scrub_text("\n".join(lines), salt=TEST_SALT)

    assert result.total_redactions == 0
    for name in facility_names:
        assert name in result.scrubbed_text
    for term in (
        "Escherichia coli",
        "Klebsiella pneumoniae",
        "Staphylococcus aureus",
        "Pseudomonas aeruginosa",
        "Proteus mirabilis",
        "Enterococcus faecalis",
        "Acinetobacter baumannii",
        "Salmonella Typhi",
        "Amoxicillin-Clavulanate",
        "Wound swab",
        "Mkojo",
        "Damu",
        "Kidonda",
    ):
        assert term in result.scrubbed_text


def test_structured_layer_handles_extra_pii_columns_nulls_short_ids_and_cross_row_leaks() -> None:
    doc = ParsedDocument(
        parser_used="csv",
        text="",
        paragraphs=["Report prepared for Patient Name: Zaina Mwakibete (0712 345 678)"],
        rows=[
            ParsedRow(
                fields={
                    "Facility": "Mbeya Zonal Referral Hospital",
                    "Patient Name": "N/A",
                    "Next of Kin": "Halima Mwakatobe",
                    "Phone": "-",
                    "Email": "halima@example.tz",
                    "NIDA": "19900101-12345-00001-23",
                    "Makazi": "Mtaa wa Forest, Mbeya",
                    "MRN": "15",
                    "Specimen": "Urine",
                    "Organism": "Escherichia coli",
                    "Antibiotic": "Ciprofloxacin",
                    "Result": "R",
                    "Specimen Date": "2026-12-15",
                    "Age Group": "15-49",
                    "Notes": "Linked to SYN-UYO-2026-999 and CHAUSIKU",
                },
                source="Sheet1",
            ),
            ParsedRow(
                fields={
                    "Facility": "Uyole Health Centre",
                    "Patient Name": "CHAUSIKU",
                    "Next of Kin": "",
                    "Phone": "+255755112233",
                    "Email": "",
                    "NIDA": "",
                    "Makazi": "",
                    "MRN": "SYN-UYO-2026-999",
                    "Specimen": "Blood",
                    "Organism": "Klebsiella pneumoniae",
                    "Antibiotic": "Ceftriaxone",
                    "Result": "S",
                    "Specimen Date": "2026-12-16",
                    "Age Group": "50+",
                    "Notes": "Repeat culture for Halima Mwakatobe",
                },
                source="Sheet1",
            ),
        ],
        page_count=1,
        row_count=2,
    )

    result = scrub_document(doc, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    for leaked in (
        "Zaina Mwakibete",
        "0712 345 678",
        "Halima Mwakatobe",
        "halima@example.tz",
        "19900101-12345-00001-23",
        "Mtaa wa Forest",
        "CHAUSIKU",
        "+255755112233",
        "SYN-UYO-2026-999",
    ):
        assert leaked not in scrubbed

    # Short numeric lab ID ("15") hashes in MRN column without corrupting dates or age groups.
    assert format_lab_hash_token("15", TEST_SALT) in scrubbed
    assert "Specimen Date: 2026-12-15" in scrubbed
    assert "Age Group: 15-49" in scrubbed
    assert scrubbed.count(format_lab_hash_token("SYN-UYO-2026-999", TEST_SALT)) == 2


def test_scrubber_is_idempotent_and_protects_existing_lab_hash_tokens() -> None:
    # Synthetic hex token deliberately containing a 07... and 2557... digit sequence.
    tricky_token = "[LAB_HASH:0700000102abcdef255700000101abcdef19900101123450000123abcdef0123]"
    already_scrubbed = (
        f"Facility: Ruanda Health Centre | Patient Name: {REDACTED_PERSON_TOKEN} | "
        f"Phone: {REDACTED_PHONE_TOKEN} | Lab No: {tricky_token} | "
        f"Organism: Escherichia coli | Result: R"
    )

    first = scrub_text(already_scrubbed, salt=TEST_SALT)
    assert first.scrubbed_text == already_scrubbed
    assert first.total_redactions == 0
    assert first.lab_hashes_generated == 0

    second = scrub_text(first.scrubbed_text, salt=TEST_SALT)
    assert second.scrubbed_text == already_scrubbed
    assert second.total_redactions == 0


def test_scrubber_enforces_text_only_payload_guard_and_zero_network_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(TextOnlyPayloadError):
        scrub_text(b"raw image bytes", salt=TEST_SALT)  # type: ignore[arg-type]

    with pytest.raises(TextOnlyPayloadError):
        scrub_text("   \n\t  ", salt=TEST_SALT)

    with pytest.raises(TextOnlyPayloadError):
        scrub_text(
            "Facility: Uyole\nImage: data:image/png;base64,iVBORw0KGgoAAAANS",
            salt=TEST_SALT,
        )

    with pytest.raises(TextOnlyPayloadError):
        scrub_text("%PDF-1.7 raw pdf header", salt=TEST_SALT)

    with pytest.raises(TextOnlyPayloadError):
        scrub_document(
            ParsedDocument(parser_used="pdf_text", text="null\x00byte payload"),
            salt=TEST_SALT,
        )

    def _forbid_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Local PII scrubbing must never make external network calls.")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    result = scrub_text(
        "Facility: Uyole Health Centre | Patient Name: Juma Hassan | Phone: +255700000101 | "
        "Lab No: SYN-UYO-2026-101 | Organism: Escherichia coli",
        salt=TEST_SALT,
    )
    assert "Juma Hassan" not in result.scrubbed_text
    assert "+255700000101" not in result.scrubbed_text
    assert "SYN-UYO-2026-101" not in result.scrubbed_text
    assert "Escherichia coli" in result.scrubbed_text


def test_edge_cases_empty_labels_inline_fields_apostrophe_names_and_redos_safety() -> None:
    with pytest.raises(ValueError, match="null bytes"):
        hash_lab_identifier("SYN-UYO-\x00-001", TEST_SALT)

    tricky_text = "\n".join(
        [
            "Lab No:",
            "Specimen: Urine",
            "Patient Name: | Facility: Uyole Health Centre",
            "Patient Name: Juma Hassan Phone: +255712345678 Lab No: SYN-UYO-2026-777",
            "Jina la Mgonjwa: Asha Bakari Simu: 0712345678 Namba ya Maabara: SYN-RUA-2026-778",
            "Mary-Anne O'Brien | Urine | Escherichia coli | Amoxicillin-Clavulanate | R",
            "See earlier ref CUSTOM-LAB-9988 and Chausiku below.",
            "Lab No: CUSTOM-LAB-9988 | Patient Name: Chausiku",
            "Pathological token: NHIF-" + ("A1" * 40) + "!",
        ]
    )

    result = scrub_text(tricky_text, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    assert "Specimen: Urine" in scrubbed
    assert "Facility: Uyole Health Centre" in scrubbed
    assert "Amoxicillin-Clavulanate" in scrubbed
    assert "Escherichia coli" in scrubbed
    for removed in (
        "Juma Hassan",
        "+255712345678",
        "SYN-UYO-2026-777",
        "Asha Bakari",
        "0712345678",
        "SYN-RUA-2026-778",
        "Mary-Anne O'Brien",
        "CUSTOM-LAB-9988",
        "Chausiku",
    ):
        assert removed not in scrubbed

    assert scrubbed.count(format_lab_hash_token("CUSTOM-LAB-9988", TEST_SALT)) == 2
    assert format_lab_hash_token("SYN-UYO-2026-777", TEST_SALT) in scrubbed
    assert format_lab_hash_token("SYN-RUA-2026-778", TEST_SALT) in scrubbed


def test_multi_sheet_xlsx_and_paragraph_to_row_cross_reference_scrubbing() -> None:
    doc = ParsedDocument(
        parser_used="xlsx",
        text="",
        paragraphs=["Batch note for Patient Name: Salome Mwambene | Lab No: HDR-2026-5501"],
        rows=[
            ParsedRow(
                fields={
                    "Facility": "Uyole Health Centre",
                    "Lab No": "SYN-UYO-2026-101",
                    "Notes": "Linked to HDR-2026-5501 for Salome Mwambene",
                    "Organism": "Escherichia coli",
                },
                source="Week_1",
            ),
            ParsedRow(
                fields={
                    "Facility": "Ruanda Health Centre",
                    "Lab No": "SYN-RUA-2026-102",
                    "Notes": "Follow-up culture",
                    "Organism": "Klebsiella pneumoniae",
                },
                source="Week_2",
            ),
        ],
        page_count=2,
        row_count=2,
    )

    result = scrub_document(doc, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    assert "[Sheet: Week_1]" in scrubbed
    assert "[Sheet: Week_2]" in scrubbed
    assert "Salome Mwambene" not in scrubbed
    assert "HDR-2026-5501" not in scrubbed
    assert scrubbed.count(format_lab_hash_token("HDR-2026-5501", TEST_SALT)) == 2
    assert "Escherichia coli" in scrubbed
    assert "Klebsiella pneumoniae" in scrubbed
    assert result.scrub_report["page_count"] == 2
    assert result.scrub_report["row_count"] == 2


def test_delimited_labels_prose_safety_ocr_o_phones_slash_lab_ids_and_all_caps() -> None:
    text = "\n".join(
        [
            "Patient Name: CHAUSIKU (Phone: 0712345678)",
            "Patient Name: Asha (Lab No: SYN-UYO-2026-101)",
            "Patient Name: Asha (SYN-UYO-2026-101)",
            "Patient Name: Asha / Tel: 0712345678",
            "Address: Plot 14 Sokomatola (Tel: 0712345678)",
            "Patient Name is required on every report",
            "Lab ID is missing from this batch",
            "Specimen ID format is invalid",
            "Lab No SYN-UYO-2026-101 | Specimen: Urine",
            "Lab No: SYN-UYO-2026-101, SYN-UYO-2026-102",
            "Ref MRRH/2026/0451 Urine Escherichia coli",
            "Call +255 712 345 67O or O755-123-456",
            "JUMA HASSAN | Urine | Escherichia coli | R",
            "Facility: Uyole Health Centre, Juma Hassan",
            "Date: 2026-12-10  Asha Bakari  Urine  Escherichia coli",
            "Specimen: Urine (Baraka Mwakasege)",
            "Juma Hassan Uyole Health Centre",
            "Facility: Mbalizi Mission Hospital",
            "Facility: Mbalizi Health Centre",
            "FOMU YA MATOKEO YA MAABARA (AMR)",
            "SYNTHETIC TEST FIXTURE - ZERO REAL PATIENT DATA",
            "NO GROWTH AFTER 48 HOURS",
            "MBALIZI MISSION HOSPITAL",
        ]
    )

    result = scrub_text(text, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    for leaked in (
        "CHAUSIKU",
        "Asha",
        "0712345678",
        "SYN-UYO-2026-101",
        "SYN-UYO-2026-102",
        "Plot 14 Sokomatola",
        "MRRH/2026/0451",
        "+255 712 345 67O",
        "O755-123-456",
        "JUMA HASSAN",
        "Juma Hassan",
        "Asha Bakari",
        "Baraka Mwakasege",
    ):
        assert leaked not in scrubbed

    hash_101 = format_lab_hash_token("SYN-UYO-2026-101", TEST_SALT)
    hash_102 = format_lab_hash_token("SYN-UYO-2026-102", TEST_SALT)
    hash_mrrh = format_lab_hash_token("MRRH/2026/0451", TEST_SALT)

    assert f"Patient Name: {REDACTED_PERSON_TOKEN} (Phone: {REDACTED_PHONE_TOKEN})" in scrubbed
    assert f"Patient Name: {REDACTED_PERSON_TOKEN} (Lab No: {hash_101})" in scrubbed
    assert f"Patient Name: {REDACTED_PERSON_TOKEN} ({hash_101})" in scrubbed
    assert f"Patient Name: {REDACTED_PERSON_TOKEN} / Tel: {REDACTED_PHONE_TOKEN}" in scrubbed
    assert f"Address: {REDACTED_ADDRESS_TOKEN} (Tel: {REDACTED_PHONE_TOKEN})" in scrubbed
    assert f"Lab No: {hash_101}, {hash_102}" in scrubbed
    assert hash_mrrh in scrubbed
    assert f"{REDACTED_PERSON_TOKEN} Uyole Health Centre" in scrubbed

    for preserved in (
        "Patient Name is required on every report",
        "Lab ID is missing from this batch",
        "Specimen ID format is invalid",
        "Facility: Mbalizi Mission Hospital",
        "Facility: Mbalizi Health Centre",
        "FOMU YA MATOKEO YA MAABARA (AMR)",
        "SYNTHETIC TEST FIXTURE - ZERO REAL PATIENT DATA",
        "NO GROWTH AFTER 48 HOURS",
        "MBALIZI MISSION HOSPITAL",
    ):
        assert preserved in scrubbed


def test_structured_headers_sheet_names_xls_docx_duplicates_and_cross_refs() -> None:
    headerless_csv = (
        "Mbeya Zonal Referral Hospital,Juma Hassan,+255712345678,SYN-MZRH-2026-001,"
        "Urine,Escherichia coli,Ciprofloxacin,R,2026-12-08\n"
        "Uyole Health Centre,Asha Bakari,0755123456,SYN-UYO-2026-002,"
        "Blood,Klebsiella pneumoniae,Ceftriaxone,S,2026-12-09\n"
    ).encode("utf-8")
    csv_res = scrub_document(parse_csv(headerless_csv), salt=TEST_SALT)
    for secret in (
        "Juma Hassan",
        "+255712345678",
        "SYN-MZRH-2026-001",
        "Asha Bakari",
        "0755123456",
        "SYN-UYO-2026-002",
    ):
        assert secret not in csv_res.scrubbed_text
    assert format_lab_hash_token("SYN-MZRH-2026-001", TEST_SALT) in csv_res.scrubbed_text
    assert format_lab_hash_token("SYN-UYO-2026-002", TEST_SALT) in csv_res.scrubbed_text
    assert "Escherichia coli" in csv_res.scrubbed_text
    assert "Klebsiella pneumoniae" in csv_res.scrubbed_text

    dup_csv = (
        "Facility,Patient Name,Patient Name,Phone,Phone,Lab No,Lab No,"
        "Collection Site,Organism,Result\n"
        "Uyole Health Centre,Juma Hassan,Asha Bakari,+255712345678,0755123456,"
        "SYN-UYO-2026-101,SYN-UYO-2026-102,Outpatient Clinic,Escherichia coli,R\n"
    ).encode("utf-8")
    dup_res = scrub_document(parse_csv(dup_csv), salt=TEST_SALT)
    assert "Juma Hassan" not in dup_res.scrubbed_text
    assert "Asha Bakari" not in dup_res.scrubbed_text
    assert "+255712345678" not in dup_res.scrubbed_text
    assert "0755123456" not in dup_res.scrubbed_text
    assert "Collection Site: Outpatient Clinic" in dup_res.scrubbed_text
    assert dup_res.redaction_counts["person"] == 2
    assert dup_res.redaction_counts["phone"] == 2
    assert dup_res.redaction_counts["lab_number"] == 2

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Juma Hassan"
    ws1.append(["Facility", "Lab No", "Organism", "Result"])
    ws1.append(["Uyole Health Centre", "SYN-UYO-2026-101", "Escherichia coli", "R"])
    ws2 = wb.create_sheet("SYN-RUA-2026-202")
    ws2.append(["Facility", "Lab No", "Organism", "Result"])
    ws2.append(["Ruanda Health Centre", "SYN-RUA-2026-202", "Klebsiella pneumoniae", "S"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_res = scrub_document(parse_xlsx(xlsx_buf.getvalue()), salt=TEST_SALT)
    assert "Juma Hassan" not in xlsx_res.scrubbed_text
    assert "SYN-RUA-2026-202" not in xlsx_res.scrubbed_text
    assert f"[Sheet: {REDACTED_PERSON_TOKEN}]" in xlsx_res.scrubbed_text
    assert (
        f"[Sheet: {format_lab_hash_token('SYN-RUA-2026-202', TEST_SALT)}]"
        in xlsx_res.scrubbed_text
    )

    xls_bytes = _build_synthetic_biff8_xls(
        [
            (
                "AMR_Week",
                [
                    ["Kituo", "Jina la Mgonjwa", "Simu", "Namba ya Maabara", "Bakteria", "Tarehe"],
                    [
                        "Kituo cha Afya Uyole",
                        "Neema Mwakasege",
                        "+255712345678",
                        "SYN-UYO-2026-333",
                        "Escherichia coli",
                        date(2026, 12, 14),
                    ],
                ],
            )
        ]
    )
    xls_res = scrub_document(parse_xls(xls_bytes), salt=TEST_SALT)
    assert xls_res.scrub_report["parser_used"] == "xls"
    assert "Neema Mwakasege" not in xls_res.scrubbed_text
    assert "+255712345678" not in xls_res.scrubbed_text
    assert "SYN-UYO-2026-333" not in xls_res.scrubbed_text
    assert format_lab_hash_token("SYN-UYO-2026-333", TEST_SALT) in xls_res.scrubbed_text
    assert "Kituo cha Afya Uyole" in xls_res.scrubbed_text
    assert "Escherichia coli" in xls_res.scrubbed_text
    assert "2026-12-14" in xls_res.scrubbed_text

    docx_doc = Document()
    docx_doc.add_paragraph("Culture Slip")
    t1 = docx_doc.add_table(rows=3, cols=2)
    t1.cell(0, 0).text, t1.cell(0, 1).text = "Patient Name", "Juma Hassan"
    t1.cell(1, 0).text, t1.cell(1, 1).text = "Lab No", "SYN-UYO-2026-101"
    t1.cell(2, 0).text, t1.cell(2, 1).text = "Organism", "Escherichia coli"
    docx_doc.add_paragraph("Culture Slip")
    t2 = docx_doc.add_table(rows=3, cols=2)
    t2.cell(0, 0).text, t2.cell(0, 1).text = "Patient Name", "Asha Bakari"
    t2.cell(1, 0).text, t2.cell(1, 1).text = "Lab No", "SYN-UYO-2026-102"
    t2.cell(2, 0).text, t2.cell(2, 1).text = "Organism", "Klebsiella pneumoniae"
    docx_doc.add_paragraph("Weekly Summary Table")
    t3 = docx_doc.add_table(rows=2, cols=4)
    for col_idx, col_name in enumerate(["Facility", "Patient Name", "Lab No", "Organism"]):
        t3.cell(0, col_idx).text = col_name
    for col_idx, val in enumerate(
        ["Igawilo Health Centre", "Salome Mwambene", "SYN-IGA-2026-409", "Proteus mirabilis"]
    ):
        t3.cell(1, col_idx).text = val
    docx_doc.add_paragraph("Footer note: Patient Name: Baraka")
    docx_buf = io.BytesIO()
    docx_doc.save(docx_buf)

    docx_res = scrub_document(parse_docx(docx_buf.getvalue()), salt=TEST_SALT)
    for secret in (
        "Juma Hassan",
        "Asha Bakari",
        "Salome Mwambene",
        "Baraka",
        "SYN-UYO-2026-101",
        "SYN-UYO-2026-102",
        "SYN-IGA-2026-409",
    ):
        assert secret not in docx_res.scrubbed_text
    assert (
        docx_res.scrubbed_text.index("Escherichia coli")
        < docx_res.scrubbed_text.rindex("Culture Slip")
        < docx_res.scrubbed_text.index("Klebsiella pneumoniae")
    )
    assert "Proteus mirabilis" in docx_res.scrubbed_text

    cross_doc = ParsedDocument(
        parser_used="csv",
        text="",
        paragraphs=[
            "Summary for Chausiku regarding CUSTOM-9988",
            "Patient Name: Chausiku | Lab No: CUSTOM-9988",
        ],
        rows=[
            ParsedRow(
                fields={"Facility": "Uyole Health Centre", "Notes": "See CUSTOM-777 for Baraka"}
            ),
            ParsedRow(
                fields={
                    "Facility": "Uyole Health Centre",
                    "Notes": "Lab No: CUSTOM-777 | Patient Name: Baraka",
                }
            ),
        ],
        page_count=1,
        row_count=2,
    )
    cross_res = scrub_document(cross_doc, salt=TEST_SALT)
    for secret in ("Chausiku", "CUSTOM-9988", "CUSTOM-777", "Baraka"):
        assert secret not in cross_res.scrubbed_text
    assert cross_res.scrubbed_text.count(format_lab_hash_token("CUSTOM-9988", TEST_SALT)) == 2
    assert cross_res.scrubbed_text.count(format_lab_hash_token("CUSTOM-777", TEST_SALT)) == 2


def test_prescrub_text_only_guard_blocks_binary_and_media_inside_pii_fields() -> None:
    with pytest.raises(TextOnlyPayloadError):
        scrub_text("Facility: Uyole\nPatient Name: foo\x00bar", salt=TEST_SALT)

    with pytest.raises(TextOnlyPayloadError):
        scrub_text(
            "Facility: Uyole\nPatient Name: data:image/png;base64,iVBORw0KGgoAAAANS",
            salt=TEST_SALT,
        )

    with pytest.raises(TextOnlyPayloadError):
        scrub_document(
            ParsedDocument(
                parser_used="csv",
                text="",
                rows=[
                    ParsedRow(
                        fields={
                            "Patient Name": "foo\x00bar",
                            "Organism": "Escherichia coli",
                        }
                    )
                ],
            ),
            salt=TEST_SALT,
        )

    with pytest.raises(TextOnlyPayloadError):
        scrub_document(
            ParsedDocument(
                parser_used="csv",
                text="",
                rows=[
                    ParsedRow(
                        fields={
                            "Patient Name": "data:image/png;base64,iVBORw0KGgoAAAANS",
                            "Organism": "Escherichia coli",
                        }
                    )
                ],
            ),
            salt=TEST_SALT,
        )


def test_space_separated_labels_tz_phone_variants_initials_patronymics_and_header_parity() -> None:
    label_groups = (
        ("lab_number", patterns.LAB_NUMBER_LABELS),
        ("patient_name", patterns.STRICT_PERSON_LABELS + patterns.ANCHORED_PERSON_LABELS),
        ("phone", patterns.PHONE_LABELS),
        ("email", patterns.EMAIL_LABELS),
        ("id_number", patterns.ID_NUMBER_LABELS),
        ("address", patterns.ADDRESS_LABELS),
    )
    for expected_canonical, labels in label_groups:
        for label in labels:
            assert _resolve_pii_canonical_field(label) == expected_canonical

    raw_text = "\n".join(
        [
            "Facility: Uyole Health Centre  Patient: Chausiku  Specimen: Urine",
            "Kituo: Kituo cha Afya Uyole  Jina: Neema  Sampuli: Mkojo",
            "Tarehe: 2026-12-10  Mgonjwa: Amina  Sampuli: Damu",
            "Date: 2026-12-10  Name: Baraka  Specimen: Urine",
            "Specimen: Urine  Address: Plot 14, Forest Area, Mbeya",
            "Umri: 34  Makazi: Mtaa wa Sokomatola, Nyumba 12  Sampuli: Mkojo",
            "Kituo: Uyole  Anuani: Mtaa wa Ilomba, Mbeya",
            "Patient Name: Chausiku,SYN-UYO-2026-101",
            "Patient Name: Chausiku:SYN-UYO-2026-101",
            "Address: Plot 14,SYN-UYO-2026-101",
            "Phones: +2550712345678 | +255 0712 345 678 | 255 0712 345 678",
            "More phones: (+255) 712 345 678 | +255 (712) 345 678 | 0712  345  678",
            "Spaced dash phone: +255 712 - 345 - 678",
            "Juma H. Mwakasege | J. Mwakasege | J. H. Mwakasege | Dr. J. Hassan",
            "Juma bin Hassan | Asha binti Bakari | Escherichia coli",
            "Organism: E. coli | K. pneumoniae | S. aureus | P. aeruginosa | S. Typhi",
            "(Address: Plot 14, Mbeya) | (Email: patient@example.tz) | Specimen: Urine",
            "Facility: Saint Francis District Hospital | Facility Name: St. Jude",
            "Facility Address: Mbeya Municipal | Hali ya Mgonjwa: outpatient",
            "Mazingira ya Mgonjwa: inpatient | Patient Setting: inpatient",
        ]
    )

    result = scrub_text(raw_text, salt=TEST_SALT)
    scrubbed = result.scrubbed_text

    for leaked in (
        "Chausiku",
        "Neema",
        "Amina",
        "Baraka",
        "Plot 14",
        "Forest Area",
        "Mtaa wa Sokomatola",
        "Nyumba 12",
        "Mtaa wa Ilomba",
        "SYN-UYO-2026-101",
        "712345678",
        "712 345 678",
        "345  678",
        "712 - 345 - 678",
        "+255",
        "Juma",
        "Mwakasege",
        "Hassan",
        "Asha",
        "Bakari",
        "patient@example.tz",
    ):
        assert leaked not in scrubbed

    expected_lab_hash = format_lab_hash_token("SYN-UYO-2026-101", TEST_SALT)
    assert f"Patient Name: {REDACTED_PERSON_TOKEN},{expected_lab_hash}" in scrubbed
    assert f"Patient Name: {REDACTED_PERSON_TOKEN}:{expected_lab_hash}" in scrubbed
    assert f"Address: {REDACTED_ADDRESS_TOKEN},{expected_lab_hash}" in scrubbed
    assert f"(Address: {REDACTED_ADDRESS_TOKEN})" in scrubbed
    assert f"(Email: {REDACTED_EMAIL_TOKEN})" in scrubbed

    for preserved in (
        "Organism: E. coli | K. pneumoniae | S. aureus | P. aeruginosa | S. Typhi",
        "Facility: Saint Francis District Hospital",
        "Facility Name: St. Jude",
        "Facility Address: Mbeya Municipal",
        "Hali ya Mgonjwa: outpatient",
        "Mazingira ya Mgonjwa: inpatient",
        "Patient Setting: inpatient",
    ):
        assert preserved in scrubbed

    second = scrub_text(scrubbed, salt=TEST_SALT)
    assert second.scrubbed_text == scrubbed
    assert second.total_redactions == 0

    csv_with_aliases = (
        "Facility,Patients Name,Specimen Number,Insurance Number,Organism,Result\n"
        "Uyole Health Centre,Chausiku,1042,INS-889900,Escherichia coli,R\n"
    ).encode("utf-8")
    alias_res = scrub_document(parse_csv(csv_with_aliases), salt=TEST_SALT)
    for leaked in ("Chausiku", "1042", "INS-889900"):
        assert leaked not in alias_res.scrubbed_text
    assert format_lab_hash_token("1042", TEST_SALT) in alias_res.scrubbed_text
    assert alias_res.redaction_counts["person"] == 1
    assert alias_res.redaction_counts["lab_number"] == 1
    assert alias_res.redaction_counts["id_number"] == 1

    uncounted_doc = ParsedDocument(
        parser_used="csv",
        text="",
        rows=[
            ParsedRow(
                fields={
                    "Facility": "Uyole Health Centre",
                    "Organism": "Escherichia coli",
                }
            )
        ],
    )
    assert scrub_document(uncounted_doc, salt=TEST_SALT).scrub_report["row_count"] == 1

