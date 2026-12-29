import io
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from datetime import date, datetime, time

import xlrd
from lxml.etree import XMLSyntaxError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.services.parsing.base import (
    MAX_HEADER_SCAN_ROWS,
    MAX_TABULAR_COLUMNS,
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
    validate_zip_archive,
)

_MAX_CONSECUTIVE_EMPTY_ROWS = 5_000


def _format_xlsx_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat(timespec="seconds")
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value)


def _format_xls_cell(cell: xlrd.sheet.Cell, datemode: int) -> str:
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
        return ""
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return "true" if cell.value else "false"
    if cell.ctype == xlrd.XL_CELL_DATE:
        if isinstance(cell.value, (int, float)) and 0.0 <= cell.value < 1.0:
            try:
                _, _, _, hour, minute, second = xlrd.xldate_as_tuple(cell.value, datemode)
                return f"{hour:02d}:{minute:02d}:{second:02d}"
            except (ValueError, OverflowError, xlrd.xldate.XLDateError):
                return str(cell.value)
        try:
            dt = xlrd.xldate_as_datetime(cell.value, datemode)
        except (ValueError, OverflowError, xlrd.xldate.XLDateError):
            return str(cell.value)
        if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.microsecond == 0:
            return dt.date().isoformat()
        return dt.isoformat(sep=" ", timespec="seconds")
    if cell.ctype == xlrd.XL_CELL_NUMBER:
        if isinstance(cell.value, float) and cell.value.is_integer():
            return str(int(cell.value))
        return str(cell.value)
    return str(cell.value)


def _iter_non_empty_sheet_rows(raw_rows: Iterable[list[str]]) -> Iterable[list[str]]:
    consecutive_empty = 0
    for raw_row in raw_rows:
        trimmed = trim_trailing_empty(raw_row)
        if not any(cell.strip() for cell in trimmed):
            consecutive_empty += 1
            if consecutive_empty > _MAX_CONSECUTIVE_EMPTY_ROWS:
                break
            continue
        consecutive_empty = 0
        if len(trimmed) > MAX_TABULAR_COLUMNS:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"Spreadsheet exceeds maximum allowed {MAX_TABULAR_COLUMNS} columns.",
            )
        yield trimmed


def _extract_sheet_rows(
    sheet_name: str,
    raw_rows: Iterable[list[str]],
    *,
    existing_row_count: int,
) -> tuple[list[ParsedRow], list[str]]:
    row_iter = iter(_iter_non_empty_sheet_rows(raw_rows))
    initial_rows: list[list[str]] = []
    for row in row_iter:
        initial_rows.append(row)
        if len(initial_rows) >= MAX_HEADER_SCAN_ROWS + 2:
            break

    if not initial_rows:
        return [], []

    header_index = detect_header_row_index(initial_rows)
    paragraphs: list[str] = []
    for banner_row in initial_rows[:header_index]:
        banner_cells = [clean_cell_text(cell) for cell in banner_row if cell.strip()]
        if banner_cells:
            paragraphs.append(" | ".join(banner_cells))

    headers = deduplicate_headers(initial_rows[header_index])
    parsed_rows: list[ParsedRow] = []

    def _consume_row(data_row: list[str]) -> None:
        parsed_row = build_parsed_row(headers, data_row, source=sheet_name)
        if parsed_row is None:
            return
        if existing_row_count + len(parsed_rows) >= MAX_TABULAR_ROWS:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"Spreadsheet exceeds maximum allowed {MAX_TABULAR_ROWS} data rows.",
            )
        parsed_rows.append(parsed_row)

    for data_row in initial_rows[header_index + 1 :]:
        _consume_row(data_row)
    for data_row in row_iter:
        _consume_row(data_row)

    return parsed_rows, paragraphs


def _render_workbook_text(
    sheet_sections: list[tuple[str, list[str], list[ParsedRow]]],
) -> str:
    include_sheet_headers = len(sheet_sections) > 1
    blocks: list[str] = []
    for sheet_name, sheet_paragraphs, sheet_rows in sheet_sections:
        lines: list[str] = []
        if include_sheet_headers:
            lines.append(f"[Sheet: {sheet_name}]")
        lines.extend(sheet_paragraphs)
        lines.extend(format_row_as_text(row) for row in sheet_rows)
        if lines:
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def parse_xlsx(raw_bytes: bytes) -> ParsedDocument:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "XLSX file is empty.")
    validate_zip_archive(raw_bytes, "XLSX")

    try:
        workbook = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    except (
        ET.ParseError,
        XMLSyntaxError,
        InvalidFileException,
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        EOFError,
        OSError,
    ) as exc:
        raise DocumentParseError("corrupted_file", "Unable to read XLSX workbook.") from exc

    all_rows: list[ParsedRow] = []
    all_paragraphs: list[str] = []
    sheet_sections: list[tuple[str, list[str], list[ParsedRow]]] = []

    try:
        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            raw_rows = (
                [_format_xlsx_cell(cell) for cell in row]
                for row in sheet.iter_rows(values_only=True)
            )
            sheet_rows, sheet_paragraphs = _extract_sheet_rows(
                sheet_name,
                raw_rows,
                existing_row_count=len(all_rows),
            )
            if sheet_rows:
                all_rows.extend(sheet_rows)
                all_paragraphs.extend(sheet_paragraphs)
                sheet_sections.append((sheet_name, sheet_paragraphs, sheet_rows))
    except DocumentParseError:
        raise
    except (
        ET.ParseError,
        XMLSyntaxError,
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        EOFError,
        OSError,
    ) as exc:
        raise DocumentParseError("corrupted_file", "Unable to read XLSX worksheet data.") from exc
    finally:
        workbook.close()

    if not all_rows:
        raise DocumentParseError("empty_file", "XLSX workbook contains no data rows.")

    return ParsedDocument(
        parser_used="xlsx",
        text=_render_workbook_text(sheet_sections),
        rows=all_rows,
        paragraphs=all_paragraphs,
        page_count=len(sheet_sections),
        row_count=len(all_rows),
    )


def parse_xls(raw_bytes: bytes) -> ParsedDocument:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "XLS file is empty.")

    try:
        workbook = xlrd.open_workbook(
            file_contents=raw_bytes,
            on_demand=True,
            logfile=io.StringIO(),
        )
    except (xlrd.XLRDError, ValueError, IndexError, OSError, struct.error) as exc:
        raise DocumentParseError("corrupted_file", "Unable to read XLS workbook.") from exc

    all_rows: list[ParsedRow] = []
    all_paragraphs: list[str] = []
    sheet_sections: list[tuple[str, list[str], list[ParsedRow]]] = []

    try:
        for sheet_index in range(workbook.nsheets):
            sheet = workbook.sheet_by_index(sheet_index)
            try:
                raw_rows = (
                    [
                        _format_xls_cell(sheet.cell(row_idx, col_idx), workbook.datemode)
                        for col_idx in range(sheet.ncols)
                    ]
                    for row_idx in range(sheet.nrows)
                )
                sheet_rows, sheet_paragraphs = _extract_sheet_rows(
                    sheet.name,
                    raw_rows,
                    existing_row_count=len(all_rows),
                )
            finally:
                if workbook.on_demand:
                    workbook.unload_sheet(sheet_index)

            if sheet_rows:
                all_rows.extend(sheet_rows)
                all_paragraphs.extend(sheet_paragraphs)
                sheet_sections.append((sheet.name, sheet_paragraphs, sheet_rows))
    except DocumentParseError:
        raise
    except (xlrd.XLRDError, ValueError, IndexError, OSError, struct.error) as exc:
        raise DocumentParseError("corrupted_file", "Unable to read XLS worksheet data.") from exc
    finally:
        workbook.release_resources()

    if not all_rows:
        raise DocumentParseError("empty_file", "XLS workbook contains no data rows.")

    return ParsedDocument(
        parser_used="xls",
        text=_render_workbook_text(sheet_sections),
        rows=all_rows,
        paragraphs=all_paragraphs,
        page_count=len(sheet_sections),
        row_count=len(all_rows),
    )
