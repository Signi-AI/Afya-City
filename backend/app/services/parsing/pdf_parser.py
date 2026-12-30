import io
import logging
from collections.abc import Callable

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

from app.core.config import get_settings
from app.services.parsing.base import (
    MIN_PDF_PAGE_TEXT_CHARS,
    DocumentParseError,
    ParsedDocument,
    ParserName,
    normalize_text_block,
)
from app.services.parsing.ocr import OCREngine, extract_pdf_pages_with_ocr, get_ocr_engine

# Suppress pypdf internal warnings that can echo raw header bytes from malformed uploads.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)

PageOCRExtractor = Callable[[bytes, list[int]], dict[int, str]]


def _normalize_pdf_page_text(raw_text: str) -> str:
    return normalize_text_block(raw_text)


def _count_non_whitespace_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def parse_pdf(
    raw_bytes: bytes,
    *,
    max_pages: int | None = None,
    min_page_text_chars: int = MIN_PDF_PAGE_TEXT_CHARS,
    enable_ocr: bool = True,
    ocr_engine: OCREngine | None = None,
    ocr_dpi: int | None = None,
    max_ocr_pixels: int | None = None,
    page_ocr_extractor: PageOCRExtractor | None = None,
    ocr_engine_name: str | None = None,
) -> ParsedDocument:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "PDF file is empty.")

    pdf_errors = (
        PdfReadError,
        FileNotDecryptedError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        RecursionError,
        OSError,
    )

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        is_encrypted = reader.is_encrypted
    except pdf_errors as exc:
        raise DocumentParseError("corrupted_file", "Unable to read PDF document.") from exc

    if is_encrypted:
        try:
            decrypt_result = reader.decrypt("")
        except pdf_errors as exc:
            raise DocumentParseError(
                "corrupted_file", "Encrypted PDF cannot be read without a password."
            ) from exc
        if not decrypt_result:
            raise DocumentParseError(
                "corrupted_file", "Encrypted PDF cannot be read without a password."
            )

    try:
        page_count = len(reader.pages)
    except pdf_errors as exc:
        raise DocumentParseError("corrupted_file", "Unable to read PDF pages.") from exc

    if page_count == 0:
        raise DocumentParseError("empty_file", "PDF document contains no pages.")

    effective_max_pages = max_pages if max_pages is not None else get_settings().ocr_max_pdf_pages
    if effective_max_pages <= 0:
        raise ValueError("OCR max_pages must be positive.")
    if page_count > effective_max_pages:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"PDF has {page_count} pages, exceeding limit of {effective_max_pages}.",
        )

    page_texts: list[str] = []
    pages_needing_ocr: list[int] = []

    for page_index in range(page_count):
        try:
            extracted = reader.pages[page_index].extract_text() or ""
        except pdf_errors as exc:
            raise DocumentParseError(
                "corrupted_file",
                f"Failed to extract text from PDF page {page_index + 1}.",
            ) from exc

        cleaned_page = _normalize_pdf_page_text(extracted)
        page_texts.append(cleaned_page)
        if _count_non_whitespace_chars(cleaned_page) < min_page_text_chars:
            pages_needing_ocr.append(page_index)

    if not pages_needing_ocr:
        parser_used: ParserName = "pdf_text"
    elif len(pages_needing_ocr) == page_count:
        parser_used = "pdf_ocr"
    else:
        parser_used = "pdf_hybrid"

    ocr_used = False
    applied_ocr_engine: str | None = None
    if pages_needing_ocr:
        if page_ocr_extractor is not None:
            ocr_pages = page_ocr_extractor(raw_bytes, pages_needing_ocr)
            applied_ocr_engine = ocr_engine_name or (
                ocr_engine.name if ocr_engine is not None else None
            )
            ocr_used = True
        elif enable_ocr:
            active_engine = ocr_engine or get_ocr_engine()
            ocr_pages = extract_pdf_pages_with_ocr(
                raw_bytes,
                pages_needing_ocr,
                ocr_engine=active_engine,
                dpi=ocr_dpi,
                max_pages=effective_max_pages,
                max_pixels=max_ocr_pixels,
            )
            applied_ocr_engine = ocr_engine_name or active_engine.name
            ocr_used = True
        else:
            ocr_pages = {}

        if ocr_used:
            for page_index in pages_needing_ocr:
                ocr_text = _normalize_pdf_page_text(ocr_pages.get(page_index, ""))
                if ocr_text:
                    page_texts[page_index] = ocr_text

    non_empty_pages = [text for text in page_texts if text]
    combined_text = "\n\n".join(non_empty_pages)
    if ocr_used and not combined_text:
        raise DocumentParseError(
            "empty_file",
            "PDF document contains no extractable text after OCR.",
        )
    paragraphs = [line for page_text in non_empty_pages for line in page_text.splitlines() if line]

    return ParsedDocument(
        parser_used=parser_used,
        text=combined_text,
        paragraphs=paragraphs,
        page_count=page_count,
        row_count=0,
        ocr_used=ocr_used,
        ocr_engine=applied_ocr_engine,
        requires_ocr=bool(pages_needing_ocr),
        pages_needing_ocr=pages_needing_ocr,
    )
