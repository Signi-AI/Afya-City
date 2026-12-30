import io
import json
import struct
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest
import xlrd
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.core.config import Settings
from app.services.llm.base import assert_text_only_payload
from app.services.parsing import (
    DocumentParseError,
    csv_parser,
    parse_csv,
    parse_document,
    parse_docx,
    parse_pdf,
    parse_xls,
    parse_xlsx,
    resolve_canonical_header,
)
from app.services.parsing import base as parsing_base
from app.services.parsing.pdf_parser import _normalize_pdf_page_text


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


def _load_report_entry(filename: str) -> dict:
    gt = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    for entry in gt["reports"]:
        if entry["filename"] == filename:
            return entry
    raise KeyError(f"Report entry '{filename}' not found in ground_truth.json")


def _biff_record(opcode: int, payload: bytes) -> bytes:
    return struct.pack("<HH", opcode, len(payload)) + payload


def _biff8_unicode_string(text: str, length_fmt: str = "<H") -> bytes:
    return struct.pack(length_fmt, len(text)) + b"\x01" + text.encode("utf-16le")


def _wrap_ole2_workbook(workbook_stream: bytes) -> bytes:
    sector_size = 512
    min_len = max(4096, ((len(workbook_stream) + sector_size - 1) // sector_size) * sector_size)
    padded_workbook = workbook_stream.ljust(min_len, b"\x00")
    wb_sectors = len(padded_workbook) // sector_size

    fat_entries = [-3, -2]
    for idx in range(wb_sectors):
        fat_entries.append(2 + idx + 1 if idx < wb_sectors - 1 else -2)
    fat_entries.extend([-1] * (128 - len(fat_entries)))
    fat_sector = struct.pack("<128i", *fat_entries)

    def _dir_entry(
        name: str, obj_type: int, start_sect: int, size: int, child_id: int = -1
    ) -> bytes:
        utf16 = (name + "\x00").encode("utf-16le")
        return struct.pack(
            "<64sHBBiii16sIQQII4s",
            utf16.ljust(64, b"\x00"),
            len(utf16),
            obj_type,
            1,
            -1,
            -1,
            child_id,
            b"\x00" * 16,
            0,
            0,
            0,
            start_sect & 0xFFFFFFFF,
            size,
            b"\x00" * 4,
        )

    root_entry = _dir_entry("Root Entry", 5, 0xFFFFFFFE, 0, child_id=1)
    wb_entry = _dir_entry("Workbook", 2, 2, len(padded_workbook), child_id=-1)
    dir_sector = root_entry + wb_entry + (b"\x00" * 256)

    difat = [0] + [-1] * 108
    header = (
        struct.pack(
            "<8s16sHHHHH6sIIIIIIIII",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
            b"\x00" * 16,
            0x003E,
            0x0003,
            0xFFFE,
            9,
            6,
            b"\x00" * 6,
            0,
            1,
            1,
            0,
            4096,
            0xFFFFFFFE,
            0,
            0xFFFFFFFE,
            0,
        )
        + struct.pack("<109i", *difat)
    )
    return header + fat_sector + dir_sector + padded_workbook


def _build_synthetic_biff8_xls(sheets: list[tuple[str, list[list[object]]]]) -> bytes:
    sst_strings: list[str] = []
    sst_index: dict[str, int] = {}

    def _intern(text: str) -> int:
        if text not in sst_index:
            sst_index[text] = len(sst_strings)
            sst_strings.append(text)
        return sst_index[text]

    sheet_streams: list[bytes] = []
    for _, rows in sheets:
        records = [_biff_record(0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0, 0, 0, 0))]
        for row_idx, row in enumerate(rows):
            for col_idx, value in enumerate(row):
                if value is None:
                    continue
                if isinstance(value, bool):
                    records.append(
                        _biff_record(
                            0x0205,
                            struct.pack("<HHHBB", row_idx, col_idx, 15, int(value), 0),
                        )
                    )
                elif isinstance(value, date):
                    # Excel 1900 serial date (base 1899-12-30 accounts for 1900 leap-year bug).
                    serial = float((value - date(1899, 12, 30)).days)
                    records.append(
                        _biff_record(0x0203, struct.pack("<HHHd", row_idx, col_idx, 16, serial))
                    )
                elif isinstance(value, (int, float)):
                    records.append(
                        _biff_record(
                            0x0203, struct.pack("<HHHd", row_idx, col_idx, 15, float(value))
                        )
                    )
                else:
                    records.append(
                        _biff_record(
                            0x00FD,
                            struct.pack("<HHHI", row_idx, col_idx, 15, _intern(str(value))),
                        )
                    )
        records.append(_biff_record(0x000A, b""))
        sheet_streams.append(b"".join(records))

    sst_payload = struct.pack("<II", len(sst_strings), len(sst_strings)) + b"".join(
        _biff8_unicode_string(text) for text in sst_strings
    )

    def _build_globals(offsets: list[int]) -> bytes:
        records = [
            _biff_record(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0, 0, 0, 0)),
            _biff_record(0x0042, struct.pack("<H", 1200)),
            _biff_record(0x0022, struct.pack("<H", 0)),
            _biff_record(0x041E, struct.pack("<H", 164) + _biff8_unicode_string("yyyy-mm-dd")),
        ]
        for _ in range(15):
            records.append(_biff_record(0x00E0, struct.pack("<HHH", 0, 0, 0xFFF5) + b"\x00" * 14))
        records.append(_biff_record(0x00E0, struct.pack("<HHH", 0, 0, 0x0001) + b"\x00" * 14))
        records.append(_biff_record(0x00E0, struct.pack("<HHH", 0, 164, 0x0001) + b"\x00" * 14))
        for (sheet_name, _), offset in zip(sheets, offsets, strict=True):
            records.append(
                _biff_record(
                    0x0085,
                    struct.pack("<IBB", offset, 0, 0) + _biff8_unicode_string(sheet_name, "<B"),
                )
            )
        records.append(_biff_record(0x00FC, sst_payload))
        records.append(_biff_record(0x000A, b""))
        return b"".join(records)

    globals_len = len(_build_globals([0] * len(sheets)))
    offsets: list[int] = []
    position = globals_len
    for stream in sheet_streams:
        offsets.append(position)
        position += len(stream)
    return _wrap_ole2_workbook(_build_globals(offsets) + b"".join(sheet_streams))


def _build_pdf_bytes(page_texts: list[str | None]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    _, height = A4
    for page_text in page_texts:
        if page_text:
            pdf.setFont("Helvetica", 11)
            y = height - 60
            for line in page_text.splitlines():
                pdf.drawString(50, y, line)
                y -= 16
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_ocr_config_defaults_match_week3_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_key in (
        "OCR_ENGINE",
        "OCR_LANGUAGES",
        "OCR_PDF_DPI",
        "OCR_MAX_PDF_PAGES",
        "OCR_MAX_IMAGE_PIXELS",
    ):
        monkeypatch.delenv(env_key, raising=False)

    settings = Settings(_env_file=None)
    assert settings.ocr_engine == "tesseract"
    assert settings.ocr_languages == "eng+swa"
    assert settings.ocr_pdf_dpi == 200
    assert settings.ocr_max_pdf_pages == 25
    assert settings.ocr_max_image_pixels == 25_000_000


def test_resolve_canonical_header_supports_english_and_swahili_variants() -> None:
    assert resolve_canonical_header("Patient Name:") == "patient_name"
    assert resolve_canonical_header("Patient's Name") == "patient_name"
    assert resolve_canonical_header("Jina la Mgonjwa") == "patient_name"
    assert resolve_canonical_header("Namba ya Maabara") == "lab_number"
    assert resolve_canonical_header("Lab_No.") == "lab_number"
    assert resolve_canonical_header("Lab #") == "lab_number"
    assert resolve_canonical_header("Phone (2)") == "phone"
    assert resolve_canonical_header("Bakteria") == "organism"
    assert resolve_canonical_header("Dawa") == "antibiotic"
    assert resolve_canonical_header("Matokeo") == "result"
    assert resolve_canonical_header("S/I/R") == "result"
    assert resolve_canonical_header("Unmapped Custom Column") is None


def test_header_deduplication_and_null_byte_sanitization() -> None:
    assert parsing_base.deduplicate_headers(["Phone", "Phone (2)", "Phone"]) == [
        "Phone",
        "Phone (2)",
        "Phone (3)",
    ]

    headers = parsing_base.deduplicate_headers(["Facility", "Phone", "Phone"])
    row = parsing_base.build_parsed_row(headers, ["Uyole", "", "+255700000101"])
    assert row is not None
    assert row.canonical_fields["phone"] == "+255700000101"

    cleaned_cell = parsing_base.clean_cell_text("Escherichia\x00 coli")
    cleaned_pdf = _normalize_pdf_page_text("Facility: Uyole\x00Health")
    assert "\x00" not in cleaned_cell
    assert "\x00" not in cleaned_pdf
    assert assert_text_only_payload(cleaned_cell) == "Escherichia coli"
    assert assert_text_only_payload(cleaned_pdf) == "Facility: UyoleHealth"


def test_parse_en_weekly_csv_fixture() -> None:
    entry = _load_report_entry("en_weekly_table.csv")
    raw_bytes = (REPORTS_DIR / "en_weekly_table.csv").read_bytes()

    parsed = parse_document(raw_bytes, filename="en_weekly_table.csv", content_type="text/csv")

    assert parsed.parser_used == "csv"
    assert parsed.page_count == 1
    assert parsed.row_count == len(entry["records"])
    assert parsed.requires_ocr is False
    assert parsed.ocr_used is False

    for parsed_row, expected in zip(parsed.rows, entry["records"], strict=True):
        assert parsed_row.canonical_fields["facility"] == expected["facility"]
        assert parsed_row.canonical_fields["lab_number"] == expected["lab_number_synthetic"]
        assert parsed_row.canonical_fields["specimen"] == expected["specimen"]
        assert parsed_row.canonical_fields["organism"] == expected["organism"]
        assert parsed_row.canonical_fields["antibiotic"] == expected["antibiotic"]
        assert parsed_row.canonical_fields["result"] == expected["result"]
        assert parsed_row.canonical_fields["specimen_date"] == expected["specimen_date"]
        assert expected["organism"] in parsed.text
        assert expected["antibiotic"] in parsed.text


def test_parse_csv_handles_bom_semicolon_latin1_and_ragged_rows() -> None:
    csv_text = (
        "\ufeffKituo;Jina la Mgonjwa;Simu;Namba ya Maabara;Bakteria;Dawa;Matokeo\n"
        "Kituo cha Afya Uyole;Mgonjwa Mfano;0700000999;SYN-CSV-01;"
        "Escherichia coli;Ciprofloxacin;R;ExtraNote\n"
    )
    parsed_bom = parse_csv(csv_text.encode("utf-8-sig"))
    assert parsed_bom.row_count == 1
    assert parsed_bom.rows[0].canonical_fields["facility"] == "Kituo cha Afya Uyole"
    assert parsed_bom.rows[0].canonical_fields["lab_number"] == "SYN-CSV-01"
    assert parsed_bom.rows[0].fields["extra_1"] == "ExtraNote"

    latin1_bytes = (
        "Facility,Organism,Antibiotic,Result,Notes\n"
        "Mbeya Clinic,Escherichia coli,Ceftriaxone,S,Caf\xe9 ward\n"
    ).encode("latin-1")
    parsed_latin1 = parse_csv(latin1_bytes)
    assert parsed_latin1.row_count == 1
    assert "Caf\xe9 ward" in parsed_latin1.text
    assert any("latin-1" in warning.lower() for warning in parsed_latin1.warnings)

    tsv_bytes = (
        'Facility\tOrganism\tAntibiotic\tResult\n'
        '"Mbeya, TZ Referral"\tEscherichia coli\tCiprofloxacin\tR\n'
    ).encode("utf-8")
    parsed_tsv = parse_csv(tsv_bytes)
    assert parsed_tsv.row_count == 1
    assert parsed_tsv.rows[0].canonical_fields["facility"] == "Mbeya, TZ Referral"

    banner_semi_csv = (
        "Mbeya Regional Referral Hospital\n"
        "Facility;Patient Name;Phone;Lab No;Organism;Antibiotic;Result\n"
        "MRRH;Test Patient Alpha;+255700000101;SYN-CSV-02;Escherichia coli;Ciprofloxacin;R\n"
    ).encode("utf-8")
    parsed_banner = parse_csv(banner_semi_csv)
    assert parsed_banner.paragraphs == ["Mbeya Regional Referral Hospital"]
    assert parsed_banner.row_count == 1
    assert parsed_banner.rows[0].canonical_fields["patient_name"] == "Test Patient Alpha"
    assert parsed_banner.rows[0].canonical_fields["lab_number"] == "SYN-CSV-02"


def test_parse_csv_rejects_empty_header_only_binary_and_limit_exceeded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for payload in (b"", b"   \n\t\n", b"Facility,Organism,Antibiotic,Result\n"):
        with pytest.raises(DocumentParseError) as exc_info:
            parse_csv(payload)
        assert exc_info.value.error_code == "empty_file"

    pdf_bytes = (REPORTS_DIR / "en_digital_report.pdf").read_bytes()
    for binary_payload in (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", pdf_bytes, b"PK\x03\x04test"):
        with pytest.raises(DocumentParseError) as exc_info:
            parse_csv(binary_payload)
        assert exc_info.value.error_code == "corrupted_file"

    wide_csv = b"Facility,Organism\n" + b",".join([b"x"] * 250) + b"\n"
    with pytest.raises(DocumentParseError) as exc_info:
        parse_csv(wide_csv)
    assert exc_info.value.error_code == "file_limit_exceeded"

    huge_field_csv = b"Facility,Organism\n" + b"A" * 150_000 + b",E. coli\n"
    with pytest.raises(DocumentParseError) as exc_info:
        parse_csv(huge_field_csv)
    assert exc_info.value.error_code == "file_limit_exceeded"

    monkeypatch.setattr(csv_parser, "MAX_TABULAR_ROWS", 2)
    too_many_rows = (
        "Facility,Organism,Antibiotic,Result\n"
        "Facility A,E. coli,Ciprofloxacin,R\n"
        "Facility A,E. coli,Gentamicin,S\n"
        "Facility A,E. coli,Amikacin,S\n"
    ).encode("utf-8")
    with pytest.raises(DocumentParseError) as exc_info:
        parse_csv(too_many_rows)
    assert exc_info.value.error_code == "file_limit_exceeded"

    monkeypatch.setattr(parsing_base, "MAX_CELL_CHARS", 20)
    oversized_cell = (
        "Facility,Organism\n"
        "Mbeya Zonal Referral Hospital Exceeding Twenty Chars,E. coli\n"
    ).encode("utf-8")
    with pytest.raises(DocumentParseError) as exc_info:
        parse_csv(oversized_cell)
    assert exc_info.value.error_code == "file_limit_exceeded"


def test_parse_sw_weekly_xlsx_fixture() -> None:
    entry = _load_report_entry("sw_weekly_table.xlsx")
    raw_bytes = (REPORTS_DIR / "sw_weekly_table.xlsx").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="sw_weekly_table.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert parsed.parser_used == "xlsx"
    assert parsed.page_count == 1
    assert parsed.row_count == len(entry["records"])
    assert parsed.requires_ocr is False

    for parsed_row, expected in zip(parsed.rows, entry["records"], strict=True):
        assert parsed_row.source == "Ripoti_Wiki"
        assert "Kituo" in parsed_row.fields
        assert "Bakteria" in parsed_row.fields
        assert parsed_row.canonical_fields["facility"] == expected["facility"]
        assert parsed_row.canonical_fields["lab_number"] == expected["lab_number_synthetic"]
        assert parsed_row.canonical_fields["specimen"] == expected["specimen"]
        assert parsed_row.canonical_fields["organism"] == expected["organism"]
        assert parsed_row.canonical_fields["antibiotic"] == expected["antibiotic"]
        assert parsed_row.canonical_fields["result"] == expected["result"]
        assert parsed_row.canonical_fields["specimen_date"] == expected["specimen_date"]


def test_parse_xlsx_handles_multiple_sheets_title_banner_dates_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workbook = Workbook()
    first = workbook.active
    first.title = "Empty_Sheet"

    second = workbook.create_sheet("Week_1")
    second.append(["Mbeya Regional Referral Hospital"])
    second.append(["Mbeya Weekly AMR Summary"])
    second.append(["Facility", "Organism", "Antibiotic", "Result", "Specimen Date", "Count"])
    second.append(
        ["Uyole Health Centre", "Escherichia coli", "Ciprofloxacin", "R", date(2026, 12, 8), 12.0]
    )

    third = workbook.create_sheet("Week_2")
    third.append(["Kituo", "Bakteria", "Dawa", "Matokeo", "Tarehe"])
    third.append(
        [
            "Ruanda Health Centre",
            "Klebsiella pneumoniae",
            "Ceftriaxone",
            "S",
            datetime(2026, 12, 9, 0, 0, 0),
        ]
    )

    buffer = io.BytesIO()
    workbook.save(buffer)

    parsed = parse_xlsx(buffer.getvalue())
    assert parsed.parser_used == "xlsx"
    assert parsed.page_count == 2
    assert parsed.row_count == 2
    assert "[Sheet: Week_1]" in parsed.text
    assert "[Sheet: Week_2]" in parsed.text
    assert parsed.paragraphs == ["Mbeya Regional Referral Hospital", "Mbeya Weekly AMR Summary"]
    assert parsed.rows[0].canonical_fields["specimen_date"] == "2026-12-08"
    assert parsed.rows[0].fields["Count"] == "12"
    assert parsed.rows[1].canonical_fields["specimen_date"] == "2026-12-09"

    with pytest.raises(DocumentParseError) as empty_exc:
        parse_xlsx(b"")
    assert empty_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as corrupt_exc:
        parse_xlsx(b"not-a-valid-xlsx-zip")
    assert corrupt_exc.value.error_code == "corrupted_file"

    corrupt_xml_xlsx = io.BytesIO()
    with zipfile.ZipFile(corrupt_xml_xlsx, "w") as archive:
        archive.writestr("[Content_Types].xml", "<broken-xml")
    with pytest.raises(DocumentParseError) as corrupt_xml_exc:
        parse_xlsx(corrupt_xml_xlsx.getvalue())
    assert corrupt_xml_exc.value.error_code == "corrupted_file"

    zip_bomb_xlsx = io.BytesIO()
    with zipfile.ZipFile(zip_bomb_xlsx, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", "A" * 2_000)
    monkeypatch.setattr(parsing_base, "MAX_ARCHIVE_UNCOMPRESSED_BYTES", 1_024)
    with pytest.raises(DocumentParseError) as bomb_exc:
        parse_xlsx(zip_bomb_xlsx.getvalue())
    assert bomb_exc.value.error_code == "file_limit_exceeded"
    monkeypatch.undo()

    header_only_wb = Workbook()
    header_only_wb.active.append(["Facility", "Organism", "Antibiotic", "Result"])
    header_only_buf = io.BytesIO()
    header_only_wb.save(header_only_buf)
    with pytest.raises(DocumentParseError) as no_rows_exc:
        parse_xlsx(header_only_buf.getvalue())
    assert no_rows_exc.value.error_code == "empty_file"


def test_parse_synthetic_xls_converts_excel_serial_dates_and_rejects_corrupt_bytes() -> None:
    xls_bytes = _build_synthetic_biff8_xls(
        [
            ("Empty_Tab", []),
            (
                "Ripoti_1",
                [
                    ["Mbeya Regional Referral Hospital"],
                    ["Weekly AMR Culture Report"],
                    [
                        "Kituo",
                        "Namba ya Maabara",
                        "Sampuli",
                        "Bakteria",
                        "Dawa",
                        "Matokeo",
                        "Tarehe",
                        "Count",
                    ],
                    [
                        "Igawilo Health Centre",
                        "SYN-XLS-2026-01",
                        "Mkojo",
                        "Escherichia coli",
                        "Ceftriaxone",
                        "R",
                        date(2026, 12, 12),
                        5.0,
                    ],
                ],
            ),
            (
                "Ripoti_2",
                [
                    ["Facility", "Lab No", "Specimen", "Organism", "Antibiotic", "Result", "Date"],
                    [
                        "Iyunga Health Centre",
                        "SYN-XLS-2026-02",
                        "Damu",
                        "Staphylococcus aureus",
                        "Cefoxitin",
                        "S",
                        date(2026, 12, 13),
                    ],
                ],
            ),
        ]
    )

    # Confirm the synthetic binary genuinely exercises xlrd's OLE2 BIFF8 on_demand path.
    probe_wb = xlrd.open_workbook(file_contents=xls_bytes, on_demand=True, logfile=io.StringIO())
    try:
        assert probe_wb.biff_version == 80
        assert probe_wb.on_demand is True
        assert probe_wb.nsheets == 3
    finally:
        probe_wb.release_resources()

    parsed = parse_document(
        xls_bytes,
        filename="legacy_weekly_report.xls",
        content_type="application/vnd.ms-excel",
    )

    assert parsed.parser_used == "xls"
    assert parsed.page_count == 2
    assert parsed.row_count == 2
    assert parsed.requires_ocr is False
    assert parsed.paragraphs == ["Mbeya Regional Referral Hospital", "Weekly AMR Culture Report"]
    assert "[Sheet: Ripoti_1]" in parsed.text
    assert "[Sheet: Ripoti_2]" in parsed.text
    assert parsed.rows[0].canonical_fields["facility"] == "Igawilo Health Centre"
    assert parsed.rows[0].canonical_fields["lab_number"] == "SYN-XLS-2026-01"
    assert parsed.rows[0].canonical_fields["specimen_date"] == "2026-12-12"
    assert parsed.rows[0].fields["Count"] == "5"
    assert parsed.rows[1].canonical_fields["organism"] == "Staphylococcus aureus"
    assert parsed.rows[1].canonical_fields["specimen_date"] == "2026-12-13"
    assert "2026-12-12" in parsed.text

    with pytest.raises(DocumentParseError) as empty_exc:
        parse_xls(b"")
    assert empty_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as corrupt_exc:
        parse_xls(b"corrupted-xls-bytes")
    assert corrupt_exc.value.error_code == "corrupted_file"


def test_parse_en_culture_slips_docx_fixture_preserves_document_order_and_slips() -> None:
    entry = _load_report_entry("en_culture_slips.docx")
    raw_bytes = (REPORTS_DIR / "en_culture_slips.docx").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="en_culture_slips.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert parsed.parser_used == "docx"
    assert parsed.page_count == 1
    assert parsed.row_count == len(entry["records"])
    assert parsed.requires_ocr is False
    assert "Mbeya AMR Culture Lab Slips (Synthetic)" in parsed.paragraphs

    slip1_pos = parsed.text.index("Culture Slip #1")
    slip2_pos = parsed.text.index("Culture Slip #2")
    slip3_pos = parsed.text.index("Culture Slip #3")
    assert slip1_pos < slip2_pos < slip3_pos

    assert [row.source for row in parsed.rows] == [
        "Culture Slip #1",
        "Culture Slip #2",
        "Culture Slip #3",
    ]
    assert parsed.rows[0].canonical_fields["lab_number"] == "SYN-RUA-2026-201"
    assert parsed.rows[1].canonical_fields["lab_number"] == "SYN-RUA-2026-201"
    assert parsed.rows[2].canonical_fields["result"] == "X"


def test_parse_docx_supports_tabular_grids_and_rejects_empty_or_corrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = Document()
    doc.add_heading("Tabular Lab Report", level=1)
    table = doc.add_table(rows=2, cols=4)
    for idx, header in enumerate(["Facility", "Organism", "Antibiotic", "Result"]):
        table.rows[0].cells[idx].text = header
    for idx, value in enumerate(["Uyole Health Centre", "Escherichia coli", "Amikacin", "S"]):
        table.rows[1].cells[idx].text = value

    buf = io.BytesIO()
    doc.save(buf)
    parsed = parse_docx(buf.getvalue())
    assert parsed.row_count == 1
    assert parsed.rows[0].canonical_fields["organism"] == "Escherichia coli"
    assert parsed.rows[0].canonical_fields["result"] == "S"
    assert parsed.text.index("Tabular Lab Report") < parsed.text.index("Escherichia coli")

    two_col_doc = Document()
    two_col_table = two_col_doc.add_table(rows=2, cols=2)
    two_col_table.rows[0].cells[0].text = "Organism"
    two_col_table.rows[0].cells[1].text = "Zone Diameter (mm)"
    two_col_table.rows[1].cells[0].text = "Escherichia coli"
    two_col_table.rows[1].cells[1].text = "22"
    two_col_buf = io.BytesIO()
    two_col_doc.save(two_col_buf)
    parsed_two_col = parse_docx(two_col_buf.getvalue())
    assert parsed_two_col.row_count == 1
    assert parsed_two_col.rows[0].canonical_fields["organism"] == "Escherichia coli"
    assert parsed_two_col.rows[0].fields["Zone Diameter (mm)"] == "22"

    merged_kv_doc = Document()
    merged_kv_table = merged_kv_doc.add_table(rows=5, cols=2)
    merged_kv_table.cell(0, 0).merge(merged_kv_table.cell(0, 1))
    merged_kv_table.cell(0, 0).text = "CULTURE & SENSITIVITY SLIP"
    kv_pairs = [
        ("Facility", "Hospital"),
        ("Patient Name", "Test Patient Alpha"),
        ("Organism", "Escherichia coli"),
        ("Result", "R"),
    ]
    for row_idx, (label, value) in enumerate(kv_pairs, start=1):
        merged_kv_table.cell(row_idx, 0).text = label
        merged_kv_table.cell(row_idx, 1).text = value
    merged_kv_buf = io.BytesIO()
    merged_kv_doc.save(merged_kv_buf)
    parsed_merged_kv = parse_docx(merged_kv_buf.getvalue())
    assert parsed_merged_kv.row_count == 1
    assert "CULTURE & SENSITIVITY SLIP" in parsed_merged_kv.paragraphs
    assert parsed_merged_kv.rows[0].canonical_fields == {
        "facility": "Hospital",
        "patient_name": "Test Patient Alpha",
        "organism": "Escherichia coli",
        "result": "R",
    }

    single_and_nested_doc = Document()
    banner_table = single_and_nested_doc.add_table(rows=1, cols=2)
    banner_table.cell(0, 0).text = "Facility: Uyole Health Centre"
    banner_table.cell(0, 1).text = "Week: 2026-12-07"
    outer_table = single_and_nested_doc.add_table(rows=1, cols=1)
    outer_table.cell(0, 0).text = "Nested Isolate Section"
    inner_table = outer_table.cell(0, 0).add_table(rows=2, cols=2)
    inner_table.cell(0, 0).text = "Organism"
    inner_table.cell(0, 1).text = "Result"
    inner_table.cell(1, 0).text = "Klebsiella pneumoniae"
    inner_table.cell(1, 1).text = "S"
    nested_buf = io.BytesIO()
    single_and_nested_doc.save(nested_buf)
    parsed_nested = parse_docx(nested_buf.getvalue())
    assert "Facility: Uyole Health Centre | Week: 2026-12-07" in parsed_nested.text
    assert parsed_nested.row_count == 1
    assert parsed_nested.rows[0].canonical_fields == {
        "organism": "Klebsiella pneumoniae",
        "result": "S",
    }

    empty_doc = Document()
    empty_buf = io.BytesIO()
    empty_doc.save(empty_buf)
    with pytest.raises(DocumentParseError) as empty_exc:
        parse_docx(empty_buf.getvalue())
    assert empty_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as corrupt_exc:
        parse_docx(b"not-a-docx")
    assert corrupt_exc.value.error_code == "corrupted_file"

    corrupt_xml_docx = io.BytesIO()
    with zipfile.ZipFile(corrupt_xml_docx, "w") as archive:
        archive.writestr("[Content_Types].xml", "<broken-xml")
    with pytest.raises(DocumentParseError) as corrupt_xml_exc:
        parse_docx(corrupt_xml_docx.getvalue())
    assert corrupt_xml_exc.value.error_code == "corrupted_file"

    zip_bomb_docx = io.BytesIO()
    with zipfile.ZipFile(zip_bomb_docx, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "A" * 2_000)
    monkeypatch.setattr(parsing_base, "MAX_ARCHIVE_UNCOMPRESSED_BYTES", 1_024)
    with pytest.raises(DocumentParseError) as bomb_exc:
        parse_docx(zip_bomb_docx.getvalue())
    assert bomb_exc.value.error_code == "file_limit_exceeded"


def test_parse_en_digital_pdf_fixture() -> None:
    entry = _load_report_entry("en_digital_report.pdf")
    raw_bytes = (REPORTS_DIR / "en_digital_report.pdf").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="en_digital_report.pdf",
        content_type="application/pdf",
    )

    assert parsed.parser_used == "pdf_text"
    assert parsed.page_count == 1
    assert parsed.requires_ocr is False
    assert parsed.pages_needing_ocr == []
    assert parsed.ocr_used is False

    for expected in entry["records"]:
        assert expected["organism"] in parsed.text
        assert expected["antibiotic"] in parsed.text
        assert expected["lab_number_synthetic"] in parsed.text


def test_parse_sw_scanned_pdf_fixture_detects_ocr_requirement_and_supports_callback() -> None:
    raw_bytes = (REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()

    parsed_without_ocr = parse_document(
        raw_bytes,
        filename="sw_scanned_report.pdf",
        content_type="application/pdf",
        enable_ocr=False,
    )

    assert parsed_without_ocr.parser_used == "pdf_ocr"
    assert parsed_without_ocr.page_count == 1
    assert parsed_without_ocr.requires_ocr is True
    assert parsed_without_ocr.pages_needing_ocr == [0]
    assert parsed_without_ocr.ocr_used is False
    assert parsed_without_ocr.text == ""

    parsed_default_ocr = parse_document(
        raw_bytes,
        filename="sw_scanned_report.pdf",
        content_type="application/pdf",
    )
    assert parsed_default_ocr.parser_used == "pdf_ocr"
    assert parsed_default_ocr.ocr_used is True
    assert parsed_default_ocr.ocr_engine == "tesseract_eng_swa"
    assert "Proteus mirabilis" in parsed_default_ocr.text

    def fake_ocr(_pdf_bytes: bytes, page_indices: list[int]) -> dict[int, str]:
        assert page_indices == [0]
        return {0: "Kituo: Igawilo Health Centre\nBakteria: Proteus mirabilis\nMatokeo: R"}

    parsed_with_ocr = parse_pdf(
        raw_bytes,
        page_ocr_extractor=fake_ocr,
        ocr_engine_name="tesseract_eng_swa",
    )
    assert parsed_with_ocr.parser_used == "pdf_ocr"
    assert parsed_with_ocr.requires_ocr is True
    assert parsed_with_ocr.ocr_used is True
    assert parsed_with_ocr.ocr_engine == "tesseract_eng_swa"
    assert "Proteus mirabilis" in parsed_with_ocr.text

    with pytest.raises(DocumentParseError) as empty_ocr_exc:
        parse_pdf(
            raw_bytes,
            page_ocr_extractor=lambda _b, _p: {0: "   "},
            ocr_engine_name="tesseract_eng_swa",
        )
    assert empty_ocr_exc.value.error_code == "empty_file"


def test_parse_pdf_handles_hybrid_pages_page_caps_encrypted_and_corrupt() -> None:
    hybrid_bytes = _build_pdf_bytes(
        [
            "Facility: Iyunga Health Centre\n"
            "Organism: Escherichia coli\n"
            "Antibiotic: Ciprofloxacin\n"
            "Result: R",
            None,
        ]
    )
    parsed_hybrid = parse_pdf(hybrid_bytes)
    assert parsed_hybrid.parser_used == "pdf_hybrid"
    assert parsed_hybrid.page_count == 2
    assert parsed_hybrid.requires_ocr is True
    assert parsed_hybrid.pages_needing_ocr == [1]
    assert "Escherichia coli" in parsed_hybrid.text

    with pytest.raises(DocumentParseError) as limit_exc:
        parse_pdf(hybrid_bytes, max_pages=1)
    assert limit_exc.value.error_code == "file_limit_exceeded"

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("synthetic-secret")
    encrypted_buf = io.BytesIO()
    writer.write(encrypted_buf)
    with pytest.raises(DocumentParseError) as enc_exc:
        parse_pdf(encrypted_buf.getvalue())
    assert enc_exc.value.error_code == "corrupted_file"

    with pytest.raises(DocumentParseError) as empty_exc:
        parse_pdf(b"")
    assert empty_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as corrupt_exc:
        parse_pdf(b"not-a-pdf-file")
    assert corrupt_exc.value.error_code == "corrupted_file"


def test_parse_document_dispatches_by_mime_and_flags_images_or_unsupported_formats() -> None:
    csv_bytes = (REPORTS_DIR / "en_weekly_table.csv").read_bytes()
    parsed = parse_document(
        csv_bytes,
        filename="weekly_export",
        content_type="text/csv; charset=utf-8",
    )
    assert parsed.parser_used == "csv"
    assert parsed.row_count == 4

    parsed_trimmed = parse_document(csv_bytes, filename="  en_weekly_table.CSV  ")
    assert parsed_trimmed.parser_used == "csv"
    assert parsed_trimmed.row_count == 4

    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    parsed_png = parse_document(png_bytes, filename="en_scanned_slip.png", content_type="image/png")
    assert parsed_png.parser_used == "image_ocr"
    assert parsed_png.ocr_used is True
    assert parsed_png.ocr_engine == "tesseract_eng_swa"
    assert "Staphylococcus aureus" in parsed_png.text

    with pytest.raises(DocumentParseError) as ocr_exc:
        parse_document(
            png_bytes,
            filename="en_scanned_slip.png",
            content_type="image/png",
            enable_ocr=False,
        )
    assert ocr_exc.value.error_code == "ocr_required"

    with pytest.raises(DocumentParseError) as unsupported_exc:
        parse_document(b"PK\x03\x04", filename="archive.zip", content_type="application/zip")
    assert unsupported_exc.value.error_code == "unsupported_format"
