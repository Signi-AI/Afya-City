import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Literal

ParserName = Literal[
    "csv",
    "xlsx",
    "xls",
    "docx",
    "pdf_text",
    "pdf_ocr",
    "pdf_hybrid",
    "image_ocr",
]

MAX_TABULAR_ROWS = 10_000
MAX_TABULAR_COLUMNS = 200
MAX_CELL_CHARS = 4_000
MAX_DOCX_PARAGRAPHS = 10_000
MIN_PDF_PAGE_TEXT_CHARS = 30
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2_000
MAX_HEADER_SCAN_ROWS = 10

_HEADER_PUNCT_RE = re.compile(r"[:_\-/.()'\"`]+")
_WHITESPACE_RE = re.compile(r"\s+")
_DEDUP_SUFFIX_RE = re.compile(r"\s*\(\d+\)$")

HEADER_ALIASES: dict[str, str] = {
    "facility": "facility",
    "facility name": "facility",
    "health facility": "facility",
    "hospital": "facility",
    "clinic": "facility",
    "kituo": "facility",
    "kituo cha afya": "facility",
    "hospitali": "facility",
    "jina la kituo": "facility",
    "patient name": "patient_name",
    "patient s name": "patient_name",
    "name": "patient_name",
    "full name": "patient_name",
    "patient": "patient_name",
    "jina la mgonjwa": "patient_name",
    "jina": "patient_name",
    "mgonjwa": "patient_name",
    "phone": "phone",
    "phone no": "phone",
    "phone number": "phone",
    "mobile": "phone",
    "tel": "phone",
    "telephone": "phone",
    "contact": "phone",
    "simu": "phone",
    "namba ya simu": "phone",
    "simu ya mgonjwa": "phone",
    "email": "email",
    "e mail": "email",
    "email address": "email",
    "barua pepe": "email",
    "nida": "id_number",
    "nhif": "id_number",
    "national id": "id_number",
    "id number": "id_number",
    "insurance id": "id_number",
    "namba ya nida": "id_number",
    "namba ya nhif": "id_number",
    "kitambulisho": "id_number",
    "address": "address",
    "residential address": "address",
    "residence": "address",
    "makazi": "address",
    "anuani": "address",
    "anwani": "address",
    "lab no": "lab_number",
    "lab number": "lab_number",
    "lab id": "lab_number",
    "lab ref": "lab_number",
    "specimen id": "lab_number",
    "specimen no": "lab_number",
    "sample id": "lab_number",
    "sample no": "lab_number",
    "patient id": "lab_number",
    "patient no": "lab_number",
    "file no": "lab_number",
    "file number": "lab_number",
    "namba ya maabara": "lab_number",
    "namba ya faili": "lab_number",
    "namba ya sampuli": "lab_number",
    "namba ya mgonjwa": "lab_number",
    "specimen": "specimen",
    "specimen type": "specimen",
    "sample": "specimen",
    "sample type": "specimen",
    "sampuli": "specimen",
    "aina ya sampuli": "specimen",
    "organism": "organism",
    "pathogen": "organism",
    "isolate": "organism",
    "bacteria": "organism",
    "bakteria": "organism",
    "vimelea": "organism",
    "antibiotic": "antibiotic",
    "antimicrobial": "antibiotic",
    "drug": "antibiotic",
    "agent": "antibiotic",
    "dawa": "antibiotic",
    "antibiotiki": "antibiotic",
    "result": "result",
    "ast": "result",
    "ast result": "result",
    "susceptibility": "result",
    "interpretation": "result",
    "sir": "result",
    "s i r": "result",
    "matokeo": "result",
    "majibu": "result",
    "specimen date": "specimen_date",
    "collection date": "specimen_date",
    "sample date": "specimen_date",
    "date": "specimen_date",
    "test date": "specimen_date",
    "report date": "specimen_date",
    "tarehe": "specimen_date",
    "tarehe ya sampuli": "specimen_date",
    "tarehe ya kipimo": "specimen_date",
    "age group": "age_group",
    "age": "age_group",
    "kundi la umri": "age_group",
    "umri": "age_group",
    "sex": "sex",
    "gender": "sex",
    "jinsia": "sex",
    "patient setting": "patient_setting",
    "setting": "patient_setting",
    "ward type": "patient_setting",
    "admission status": "patient_setting",
    "hali ya mgonjwa": "patient_setting",
    "mazingira ya mgonjwa": "patient_setting",
}


class DocumentParseError(ValueError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(slots=True)
class ParsedRow:
    fields: dict[str, str]
    canonical_fields: dict[str, str] = field(default_factory=dict)
    source: str | None = None


@dataclass(slots=True)
class ParsedDocument:
    parser_used: ParserName
    text: str
    rows: list[ParsedRow] = field(default_factory=list)
    paragraphs: list[str] = field(default_factory=list)
    page_count: int = 1
    row_count: int = 0
    ocr_used: bool = False
    ocr_engine: str | None = None
    requires_ocr: bool = False
    pages_needing_ocr: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def clean_cell_text(raw_value: str) -> str:
    sanitized = raw_value.replace("\ufeff", "").replace("\x00", "")
    collapsed = _WHITESPACE_RE.sub(" ", sanitized).strip()
    if len(collapsed) > MAX_CELL_CHARS:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"Cell text length exceeds maximum allowed {MAX_CELL_CHARS} characters.",
        )
    return collapsed


def normalize_text_block(raw_text: str) -> str:
    normalized = (
        raw_text.replace("\ufeff", "")
        .replace("\x00", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    lines = [" ".join(line.split()) for line in normalized.splitlines()]
    return "\n".join(line for line in lines if line)


def validate_zip_archive(raw_bytes: bytes, format_label: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            infos = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise DocumentParseError(
            "corrupted_file",
            f"Unable to read {format_label} archive.",
        ) from exc

    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"{format_label} archive exceeds maximum allowed {MAX_ARCHIVE_ENTRIES} entries.",
        )

    total_uncompressed = 0
    for info in infos:
        if info.file_size < 0:
            raise DocumentParseError(
                "corrupted_file",
                f"{format_label} archive contains invalid entry size.",
            )
        total_uncompressed += info.file_size
        if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"{format_label} archive uncompressed size exceeds safety limit.",
            )


def normalize_header_key(header: str) -> str:
    expanded = header.replace("\ufeff", "").replace("\x00", "").replace("#", " no ").lower()
    cleaned = _HEADER_PUNCT_RE.sub(" ", expanded)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def resolve_canonical_header(header: str) -> str | None:
    direct = HEADER_ALIASES.get(normalize_header_key(header))
    if direct is not None:
        return direct
    stripped = _DEDUP_SUFFIX_RE.sub("", header).strip()
    if stripped and stripped != header.strip():
        return HEADER_ALIASES.get(normalize_header_key(stripped))
    return None


def trim_trailing_empty(cells: list[str]) -> list[str]:
    end = len(cells)
    while end > 0 and not cells[end - 1].strip():
        end -= 1
    return cells[:end]


def detect_header_row_index(
    rows: list[list[str]],
    *,
    max_scan: int = MAX_HEADER_SCAN_ROWS,
) -> int:
    if len(rows) < 2:
        return 0

    first_non_blank = [cell for cell in rows[0] if cell.strip()]
    first_matches = sum(1 for cell in first_non_blank if resolve_canonical_header(cell) is not None)
    if len(first_non_blank) >= 2 and first_matches >= 1:
        return 0

    scan_limit = min(len(rows) - 1, max_scan)
    all_prior_single_cell = len(first_non_blank) <= 1

    for index in range(1, scan_limit + 1):
        non_blank = [cell for cell in rows[index] if cell.strip()]
        matches = sum(1 for cell in non_blank if resolve_canonical_header(cell) is not None)
        if len(non_blank) >= 2 and (
            (all_prior_single_cell and matches >= 1) or matches >= 2
        ):
            return index
        if len(non_blank) >= 2 and matches >= 1:
            return 0
        if len(non_blank) > 1:
            all_prior_single_cell = False

    return 0


def deduplicate_headers(raw_headers: list[str]) -> list[str]:
    trimmed = trim_trailing_empty(raw_headers)
    if len(trimmed) > MAX_TABULAR_COLUMNS:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"Table exceeds maximum allowed {MAX_TABULAR_COLUMNS} columns.",
        )
    seen: dict[str, int] = {}
    used: set[str] = set()
    resolved: list[str] = []
    for index, raw_header in enumerate(trimmed, start=1):
        base = clean_cell_text(raw_header) or f"column_{index}"
        count = seen.get(base, 0) + 1
        candidate = base if count == 1 else f"{base} ({count})"
        while candidate in used:
            count += 1
            candidate = f"{base} ({count})"
        seen[base] = count
        used.add(candidate)
        resolved.append(candidate)
    return resolved


def build_parsed_row(
    headers: list[str],
    values: list[str],
    *,
    source: str | None = None,
) -> ParsedRow | None:
    trimmed_values = trim_trailing_empty(values)
    if len(trimmed_values) > MAX_TABULAR_COLUMNS:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"Row exceeds maximum allowed {MAX_TABULAR_COLUMNS} columns.",
        )
    cleaned_values = [clean_cell_text(value) for value in trimmed_values]
    if not any(cleaned_values):
        return None

    fields: dict[str, str] = {}
    canonical_fields: dict[str, str] = {}

    for index, header in enumerate(headers):
        value = cleaned_values[index] if index < len(cleaned_values) else ""
        fields[header] = value
        canonical = resolve_canonical_header(header)
        if canonical and value and canonical not in canonical_fields:
            canonical_fields[canonical] = value

    extra_index = 1
    for overflow_value in cleaned_values[len(headers) :]:
        if overflow_value:
            fields[f"extra_{extra_index}"] = overflow_value
            extra_index += 1

    return ParsedRow(fields=fields, canonical_fields=canonical_fields, source=source)


def format_row_as_text(row: ParsedRow) -> str:
    return " | ".join(f"{key}: {value}" for key, value in row.fields.items() if value)
