from pathlib import Path

from app.services.parsing.base import (
    HEADER_ALIASES,
    MAX_CELL_CHARS,
    MAX_DOCX_PARAGRAPHS,
    MAX_TABULAR_COLUMNS,
    MAX_TABULAR_ROWS,
    MIN_PDF_PAGE_TEXT_CHARS,
    DocumentParseError,
    ParsedDocument,
    ParsedRow,
    ParserName,
    resolve_canonical_header,
)
from app.services.parsing.csv_parser import parse_csv
from app.services.parsing.docx_parser import parse_docx
from app.services.parsing.excel_parser import parse_xls, parse_xlsx
from app.services.parsing.ocr import (
    DEFAULT_OCR_TIMEOUT_SECONDS,
    DEFAULT_TESSERACT_CONFIG,
    OCREngine,
    OCRPageResult,
    TesseractOCREngine,
    extract_pdf_pages_with_ocr,
    get_ocr_engine,
    parse_image,
    preprocess_image_for_ocr,
)
from app.services.parsing.pdf_parser import PageOCRExtractor, parse_pdf

_MIME_TO_EXTENSION: dict[str, str] = {
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/plain": ".csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
}

_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg"})


def _resolve_extension(filename: str, content_type: str | None) -> str:
    extension = Path(filename.strip()).suffix.lower()
    if extension:
        return extension
    if content_type:
        normalized_mime = content_type.split(";", 1)[0].strip().lower()
        return _MIME_TO_EXTENSION.get(normalized_mime, "")
    return ""


def parse_document(
    raw_bytes: bytes,
    *,
    filename: str,
    content_type: str | None = None,
    max_pdf_pages: int | None = None,
    max_ocr_pixels: int | None = None,
    ocr_dpi: int | None = None,
    ocr_engine: OCREngine | None = None,
    enable_ocr: bool = True,
    page_ocr_extractor: PageOCRExtractor | None = None,
    ocr_engine_name: str | None = None,
) -> ParsedDocument:
    extension = _resolve_extension(filename, content_type)
    if extension == ".csv":
        return parse_csv(raw_bytes)
    if extension == ".xlsx":
        return parse_xlsx(raw_bytes)
    if extension == ".xls":
        return parse_xls(raw_bytes)
    if extension == ".docx":
        return parse_docx(raw_bytes)
    if extension == ".pdf":
        return parse_pdf(
            raw_bytes,
            max_pages=max_pdf_pages,
            enable_ocr=enable_ocr,
            ocr_engine=ocr_engine,
            ocr_dpi=ocr_dpi,
            max_ocr_pixels=max_ocr_pixels,
            page_ocr_extractor=page_ocr_extractor,
            ocr_engine_name=ocr_engine_name,
        )
    if extension in _IMAGE_EXTENSIONS:
        if not enable_ocr:
            raise DocumentParseError(
                "ocr_required",
                f"Image format '{extension}' requires local OCR processing.",
            )
        return parse_image(
            raw_bytes,
            ocr_engine=ocr_engine,
            max_pixels=max_ocr_pixels,
        )
    raise DocumentParseError(
        "unsupported_format",
        f"Unsupported file format '{extension or '(none)'}'.",
    )


__all__ = [
    "DEFAULT_OCR_TIMEOUT_SECONDS",
    "DEFAULT_TESSERACT_CONFIG",
    "DocumentParseError",
    "HEADER_ALIASES",
    "MAX_CELL_CHARS",
    "MAX_DOCX_PARAGRAPHS",
    "MAX_TABULAR_COLUMNS",
    "MAX_TABULAR_ROWS",
    "MIN_PDF_PAGE_TEXT_CHARS",
    "OCREngine",
    "OCRPageResult",
    "PageOCRExtractor",
    "ParsedDocument",
    "ParsedRow",
    "ParserName",
    "TesseractOCREngine",
    "extract_pdf_pages_with_ocr",
    "get_ocr_engine",
    "parse_csv",
    "parse_document",
    "parse_docx",
    "parse_image",
    "parse_pdf",
    "parse_xls",
    "parse_xlsx",
    "preprocess_image_for_ocr",
    "resolve_canonical_header",
]
