import io
import zipfile

from docx import Document
from docx.document import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml.etree import XMLSyntaxError

from app.services.parsing.base import (
    MAX_DOCX_PARAGRAPHS,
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
    resolve_canonical_header,
    validate_zip_archive,
)

_MAX_TABLE_NESTING_DEPTH = 5


def _extract_table_content(
    table: Table,
    doc: DocxDocument,
    *,
    max_grid_rows: int,
) -> tuple[list[list[str]], list[Table]]:
    grid: list[list[str]] = []
    nested_tables: list[Table] = []
    for row in table.rows:
        cells: list[str] = []
        seen_tcs: set[int] = set()
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            cells.append(clean_cell_text(cell.text))
            for child in cell._tc.iterchildren():
                if isinstance(child, CT_Tbl):
                    nested_tables.append(Table(child, doc))
        if any(cells):
            grid.append(cells)
            if len(grid) > max_grid_rows:
                raise DocumentParseError(
                    "file_limit_exceeded",
                    f"DOCX tables exceed maximum allowed {MAX_TABULAR_ROWS} data rows.",
                )
    return grid, nested_tables


def _is_key_value_table(grid: list[list[str]]) -> bool:
    if len(grid) < 2 or not all(len(row) == 2 for row in grid):
        return False

    first_row_header_matches = sum(
        1 for cell in grid[0] if resolve_canonical_header(cell) is not None
    )
    first_col_header_matches = sum(
        1 for row in grid if resolve_canonical_header(row[0]) is not None
    )
    second_col_header_matches = sum(
        1 for row in grid if resolve_canonical_header(row[1]) is not None
    )

    if len(grid) == 2 and first_row_header_matches == 2:
        return False
    return first_col_header_matches >= 2 and first_col_header_matches > second_col_header_matches


def _peel_leading_single_cell_banners(grid: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    banners: list[str] = []
    index = 0
    while index < len(grid) - 1:
        non_blank = [cell for cell in grid[index] if cell]
        if len(non_blank) == 1 and len(grid[index + 1]) >= 2:
            banners.append(non_blank[0])
            index += 1
        else:
            break
    return banners, grid[index:]


def _parse_key_value_table(
    grid: list[list[str]],
    *,
    source: str | None,
) -> tuple[ParsedRow | None, list[str]]:
    labels = deduplicate_headers([row[0] for row in grid])
    values = [row[1] for row in grid]
    parsed_row = build_parsed_row(labels, values, source=source)
    if parsed_row is None:
        return None, []
    lines = [f"{key}: {value}" for key, value in parsed_row.fields.items() if value]
    return parsed_row, lines


def _parse_grid_table(
    grid: list[list[str]],
    *,
    source: str | None,
    existing_row_count: int,
) -> tuple[list[str], list[ParsedRow], list[str]]:
    header_index = detect_header_row_index(grid)
    banner_lines: list[str] = []
    for banner_row in grid[:header_index]:
        banner_cells = [cell for cell in banner_row if cell]
        if banner_cells:
            banner_lines.append(" | ".join(banner_cells))

    headers = deduplicate_headers(grid[header_index])
    parsed_rows: list[ParsedRow] = []
    lines: list[str] = []

    for data_row in grid[header_index + 1 :]:
        parsed_row = build_parsed_row(headers, data_row, source=source)
        if parsed_row is None:
            continue
        if existing_row_count + len(parsed_rows) >= MAX_TABULAR_ROWS:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"DOCX tables exceed maximum allowed {MAX_TABULAR_ROWS} data rows.",
            )
        parsed_rows.append(parsed_row)
        lines.append(format_row_as_text(parsed_row))

    return banner_lines, parsed_rows, lines


def _append_paragraph(
    text: str,
    *,
    paragraphs: list[str],
    text_blocks: list[str],
) -> None:
    if len(paragraphs) >= MAX_DOCX_PARAGRAPHS:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"DOCX exceeds maximum allowed {MAX_DOCX_PARAGRAPHS} paragraphs.",
        )
    paragraphs.append(text)
    text_blocks.append(text)


def _process_table(
    table: Table,
    doc: DocxDocument,
    *,
    source: str | None,
    paragraphs: list[str],
    rows: list[ParsedRow],
    text_blocks: list[str],
    depth: int = 0,
) -> None:
    if depth > _MAX_TABLE_NESTING_DEPTH:
        return

    remaining_rows = max(0, MAX_TABULAR_ROWS - len(rows))
    grid, nested_tables = _extract_table_content(
        table,
        doc,
        max_grid_rows=remaining_rows + MAX_HEADER_SCAN_ROWS + 2,
    )

    table_source = source
    if grid:
        leading_banners, body_grid = _peel_leading_single_cell_banners(grid)
        for banner in leading_banners:
            _append_paragraph(banner, paragraphs=paragraphs, text_blocks=text_blocks)
            table_source = banner

        if len(body_grid) == 1:
            single_row = [cell for cell in body_grid[0] if cell]
            if len(body_grid[0]) == 2 and resolve_canonical_header(body_grid[0][0]) is not None:
                parsed_row, slip_lines = _parse_key_value_table(body_grid, source=table_source)
                if parsed_row is not None:
                    if len(rows) >= MAX_TABULAR_ROWS:
                        raise DocumentParseError(
                            "file_limit_exceeded",
                            f"DOCX tables exceed maximum allowed {MAX_TABULAR_ROWS} data rows.",
                        )
                    rows.append(parsed_row)
                    text_blocks.append("\n".join(slip_lines))
            elif single_row:
                line = " | ".join(single_row)
                _append_paragraph(line, paragraphs=paragraphs, text_blocks=text_blocks)
                table_source = line
        elif _is_key_value_table(body_grid):
            parsed_row, slip_lines = _parse_key_value_table(body_grid, source=table_source)
            if parsed_row is not None:
                if len(rows) >= MAX_TABULAR_ROWS:
                    raise DocumentParseError(
                        "file_limit_exceeded",
                        f"DOCX tables exceed maximum allowed {MAX_TABULAR_ROWS} data rows.",
                    )
                rows.append(parsed_row)
                text_blocks.append("\n".join(slip_lines))
        else:
            banner_lines, table_rows, table_lines = _parse_grid_table(
                body_grid,
                source=table_source,
                existing_row_count=len(rows),
            )
            for banner in banner_lines:
                _append_paragraph(banner, paragraphs=paragraphs, text_blocks=text_blocks)
            rows.extend(table_rows)
            if table_lines:
                text_blocks.append("\n".join(table_lines))

    for nested_table in nested_tables:
        _process_table(
            nested_table,
            doc,
            source=table_source,
            paragraphs=paragraphs,
            rows=rows,
            text_blocks=text_blocks,
            depth=depth + 1,
        )


def parse_docx(raw_bytes: bytes) -> ParsedDocument:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "DOCX file is empty.")
    validate_zip_archive(raw_bytes, "DOCX")

    try:
        doc = Document(io.BytesIO(raw_bytes))
    except (
        PackageNotFoundError,
        XMLSyntaxError,
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        OSError,
    ) as exc:
        raise DocumentParseError("corrupted_file", "Unable to read DOCX document.") from exc

    paragraphs: list[str] = []
    rows: list[ParsedRow] = []
    text_blocks: list[str] = []
    current_section: str | None = None

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph_text = clean_cell_text(Paragraph(child, doc).text)
            if not paragraph_text:
                continue
            _append_paragraph(paragraph_text, paragraphs=paragraphs, text_blocks=text_blocks)
            current_section = paragraph_text
        elif isinstance(child, CT_Tbl):
            _process_table(
                Table(child, doc),
                doc,
                source=current_section,
                paragraphs=paragraphs,
                rows=rows,
                text_blocks=text_blocks,
            )

    if not paragraphs and not rows:
        raise DocumentParseError("empty_file", "DOCX document contains no text or tables.")

    return ParsedDocument(
        parser_used="docx",
        text="\n\n".join(text_blocks),
        rows=rows,
        paragraphs=paragraphs,
        page_count=1,
        row_count=len(rows),
    )
