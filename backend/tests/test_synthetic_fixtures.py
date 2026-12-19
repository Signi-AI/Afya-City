import csv
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pypdf import PdfReader

from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload


def _resolve_synthetic_dir() -> Path:
    backend_dir = Path(__file__).resolve().parents[1]
    candidates = (
        backend_dir / "fixtures" / "synthetic",
        backend_dir.parent / "fixtures" / "synthetic",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"Could not locate fixtures/synthetic in any of: {[str(c) for c in candidates]}"
    )


SYNTHETIC_DIR = _resolve_synthetic_dir()
REPORTS_DIR = SYNTHETIC_DIR / "reports"
GROUND_TRUTH_PATH = SYNTHETIC_DIR / "ground_truth.json"

EXPECTED_FILENAMES = {
    "en_weekly_table.csv",
    "sw_weekly_table.xlsx",
    "en_culture_slips.docx",
    "en_digital_report.pdf",
    "sw_scanned_report.pdf",
    "en_scanned_slip.png",
    "sw_phone_photo_slip.jpg",
}


def _load_ground_truth() -> dict:
    return json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))


def _load_report_entry(filename: str) -> dict:
    gt = _load_ground_truth()
    for entry in gt["reports"]:
        if entry["filename"] == filename:
            return entry
    raise KeyError(f"Report entry '{filename}' not found in ground_truth.json")


def _load_generator_module() -> ModuleType:
    script_path = SYNTHETIC_DIR / "generate_fixtures.py"
    spec = importlib.util.spec_from_file_location("generate_fixtures", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_seven_report_files_exist_and_match_manifest() -> None:
    actual_files = {
        path.name
        for path in REPORTS_DIR.iterdir()
        if path.is_file() and path.name != ".gitkeep"
    }
    assert actual_files == EXPECTED_FILENAMES

    gt = _load_ground_truth()
    manifest_files = {entry["filename"] for entry in gt["reports"]}
    assert manifest_files == EXPECTED_FILENAMES

    for entry in gt["reports"]:
        report_path = SYNTHETIC_DIR / entry["relative_path"]
        assert report_path.is_file()
        assert report_path.stat().st_size > 0


def test_ground_truth_schema_and_planted_edge_cases() -> None:
    gt = _load_ground_truth()
    assert gt["synthetic_only"] is True
    assert gt["report_type"] == "amr_culture"
    assert gt["schema_version"] == "1.0"
    assert len(gt["reports"]) == 7

    languages = {entry["language"] for entry in gt["reports"]}
    assert languages == {"en", "sw"}

    formats = {entry["format"] for entry in gt["reports"]}
    assert formats == {"csv", "xlsx", "docx", "pdf", "png", "jpg"}

    union_pii = sorted(
        {item["value"] for entry in gt["reports"] for item in entry["planted_pii"]}
    )
    assert gt["planted_pii"] == union_pii
    assert len(union_pii) > 0

    docx_entry = _load_report_entry("en_culture_slips.docx")
    docx_flags = {flag for rec in docx_entry["records"] for flag in rec["expected_flags"]}
    assert {"duplicate", "invalid_result"} <= docx_flags


def test_en_weekly_csv_matches_ground_truth() -> None:
    entry = _load_report_entry("en_weekly_table.csv")
    csv_path = REPORTS_DIR / "en_weekly_table.csv"
    raw_text = csv_path.read_text(encoding="utf-8")

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == len(entry["records"])
    for expected in entry["records"]:
        assert expected["organism"] in raw_text
        assert expected["antibiotic"] in raw_text
        assert expected["lab_number_synthetic"] in raw_text

    for pii_item in entry["planted_pii"]:
        assert pii_item["value"] in raw_text


def test_sw_weekly_xlsx_has_swahili_headers_and_records() -> None:
    entry = _load_report_entry("sw_weekly_table.xlsx")
    workbook = load_workbook(REPORTS_DIR / "sw_weekly_table.xlsx", read_only=True)
    sheet = workbook["Ripoti_Wiki"]
    all_rows = list(sheet.iter_rows(values_only=True))
    workbook.close()

    headers = list(all_rows[0])
    for required_header in (
        "Kituo",
        "Jina la Mgonjwa",
        "Namba ya Maabara",
        "Sampuli",
        "Bakteria",
        "Dawa",
        "Matokeo",
        "Tarehe",
    ):
        assert required_header in headers

    data_rows = all_rows[1:]
    assert len(data_rows) == len(entry["records"])

    flat_text = " ".join(str(cell) for row in data_rows for cell in row if cell is not None)
    for pii_item in entry["planted_pii"]:
        assert pii_item["value"] in flat_text


def test_en_culture_slips_docx_contains_duplicate_and_invalid_result() -> None:
    entry = _load_report_entry("en_culture_slips.docx")
    doc = Document(str(REPORTS_DIR / "en_culture_slips.docx"))
    assert len(doc.tables) == len(entry["records"])

    table_texts = [
        "\n".join(f"{row.cells[0].text}: {row.cells[1].text}" for row in table.rows)
        for table in doc.tables
    ]
    joined = "\n\n".join(table_texts)

    duplicate_lab = entry["records"][0]["lab_number_synthetic"]
    assert joined.count(duplicate_lab) == 2

    invalid_records = [r for r in entry["records"] if "invalid_result" in r["expected_flags"]]
    assert len(invalid_records) == 1
    assert f"Result: {invalid_records[0]['result']}" in joined

    for pii_item in entry["planted_pii"]:
        assert pii_item["value"] in joined


def test_en_digital_pdf_has_selectable_text_and_pii() -> None:
    entry = _load_report_entry("en_digital_report.pdf")
    pdf_path = REPORTS_DIR / "en_digital_report.pdf"
    assert pdf_path.read_bytes().startswith(b"%PDF-")

    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) == 1
    extracted = reader.pages[0].extract_text() or ""
    assert extracted.strip() != ""

    for expected in entry["records"]:
        assert expected["organism"] in extracted
        assert expected["antibiotic"] in extracted

    for pii_item in entry["planted_pii"]:
        assert pii_item["value"] in extracted


def test_sw_scanned_pdf_is_image_only() -> None:
    pdf_path = REPORTS_DIR / "sw_scanned_report.pdf"
    assert pdf_path.read_bytes().startswith(b"%PDF-")

    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) == 1
    extracted = reader.pages[0].extract_text() or ""
    assert extracted.strip() == ""
    assert len(reader.pages[0].images) >= 1


@pytest.mark.parametrize(
    ("filename", "expected_format"),
    [
        ("en_scanned_slip.png", "PNG"),
        ("sw_phone_photo_slip.jpg", "JPEG"),
    ],
)
def test_image_fixtures_open_with_expected_format_and_dimensions(
    filename: str, expected_format: str
) -> None:
    image_path = REPORTS_DIR / filename
    with Image.open(image_path) as image:
        assert image.format == expected_format
        width, height = image.size
        assert width >= 600
        assert height >= 400


@pytest.mark.parametrize(
    "filename",
    [
        "en_scanned_slip.png",
        "sw_phone_photo_slip.jpg",
        "en_digital_report.pdf",
        "sw_scanned_report.pdf",
    ],
)
def test_binary_fixtures_are_rejected_by_text_only_llm_guard(filename: str) -> None:
    raw_bytes = (REPORTS_DIR / filename).read_bytes()
    with pytest.raises(TextOnlyPayloadError):
        assert_text_only_payload(raw_bytes)


def test_generator_is_reproducible(tmp_path: Path) -> None:
    module = _load_generator_module()
    module.generate_synthetic_fixtures(tmp_path)

    generated_reports = {
        path.name for path in (tmp_path / "reports").iterdir() if path.is_file()
    }
    assert generated_reports == EXPECTED_FILENAMES
    for filename in EXPECTED_FILENAMES:
        assert (tmp_path / "reports" / filename).stat().st_size > 0

    assert (tmp_path / "ground_truth.json").read_bytes() == GROUND_TRUTH_PATH.read_bytes()
