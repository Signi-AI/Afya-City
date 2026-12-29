import csv
import io
from collections.abc import Iterator

from app.services.parsing.base import (
    MAX_HEADER_SCAN_ROWS,
    MAX_TABULAR_ROWS,
    DocumentParseError,
    ParsedDocument,
    ParsedRow,
    build_parsed_row,
    clean_cell_text,
    deduplicate_headers,
    detect_header_row_index,
    format_row_as_text,
    trim_trailing_empty,
)

_CANDIDATE_DELIMITERS = ",;\t|"
_SNIFF_SAMPLE_CHARS = 8192
_BINARY_MAGIC_PREFIXES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
)


def _decode_csv_bytes(raw_bytes: bytes) -> tuple[str, list[str]]:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "CSV file is empty.")
    if b"\x00" in raw_bytes or any(
        raw_bytes.startswith(prefix) for prefix in _BINARY_MAGIC_PREFIXES
    ):
        raise DocumentParseError("corrupted_file", "CSV file contains binary data.")

    warnings: list[str] = []
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw_bytes.decode("latin-1")
        warnings.append("Decoded CSV using latin-1 fallback encoding.")

    if not decoded.strip():
        raise DocumentParseError("empty_file", "CSV file contains only whitespace.")
    return decoded, warnings


def _detect_delimiter(decoded: str) -> str:
    non_empty_lines = [line for line in decoded.splitlines() if line.strip()]
    if not non_empty_lines:
        return ","

    candidate_lines = [
        line
        for line in non_empty_lines[:20]
        if any(delimiter in line for delimiter in _CANDIDATE_DELIMITERS)
    ]
    if not candidate_lines:
        return ","

    sample = "\n".join(candidate_lines)[:_SNIFF_SAMPLE_CHARS]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=_CANDIDATE_DELIMITERS)
        return dialect.delimiter
    except csv.Error:
        return max(
            _CANDIDATE_DELIMITERS,
            key=lambda delim: sum(line.count(delim) for line in candidate_lines),
        )


def _iter_non_empty_csv_rows(reader: Iterator[list[str]]) -> Iterator[list[str]]:
    try:
        for raw_row in reader:
            trimmed = trim_trailing_empty(raw_row)
            if any(cell.strip() for cell in trimmed):
                yield trimmed
    except csv.Error as exc:
        if "field larger than field limit" in str(exc).lower():
            raise DocumentParseError(
                "file_limit_exceeded",
                "CSV cell exceeds maximum supported field size.",
            ) from exc
        raise DocumentParseError("corrupted_file", "Unable to parse CSV structure.") from exc


def parse_csv(raw_bytes: bytes) -> ParsedDocument:
    decoded, warnings = _decode_csv_bytes(raw_bytes)
    delimiter = _detect_delimiter(decoded)
    row_iter = _iter_non_empty_csv_rows(csv.reader(io.StringIO(decoded), delimiter=delimiter))

    initial_rows: list[list[str]] = []
    for raw_row in row_iter:
        initial_rows.append(raw_row)
        if len(initial_rows) >= MAX_HEADER_SCAN_ROWS + 2:
            break

    if not initial_rows:
        raise DocumentParseError("empty_file", "CSV file contains no header row.")

    header_index = detect_header_row_index(initial_rows)
    paragraphs: list[str] = []
    for banner_row in initial_rows[:header_index]:
        banner_cells = [clean_cell_text(cell) for cell in banner_row if cell.strip()]
        if banner_cells:
            paragraphs.append(" | ".join(banner_cells))

    headers = deduplicate_headers(initial_rows[header_index])
    parsed_rows: list[ParsedRow] = []

    def _consume_row(raw_row: list[str]) -> None:
        parsed_row = build_parsed_row(headers, raw_row)
        if parsed_row is None:
            return
        if len(parsed_rows) >= MAX_TABULAR_ROWS:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"CSV exceeds maximum allowed {MAX_TABULAR_ROWS} data rows.",
            )
        parsed_rows.append(parsed_row)

    for raw_row in initial_rows[header_index + 1 :]:
        _consume_row(raw_row)
    for raw_row in row_iter:
        _consume_row(raw_row)

    if not parsed_rows:
        raise DocumentParseError("empty_file", "CSV file contains no data rows.")

    text_lines = [*paragraphs, *(format_row_as_text(row) for row in parsed_rows)]
    return ParsedDocument(
        parser_used="csv",
        text="\n".join(text_lines),
        rows=parsed_rows,
        paragraphs=paragraphs,
        page_count=1,
        row_count=len(parsed_rows),
        warnings=warnings,
    )
