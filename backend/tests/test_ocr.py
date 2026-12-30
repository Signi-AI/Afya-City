import concurrent.futures
import io
import json
import os
import socket
import struct
import tempfile
import zlib
from pathlib import Path

import pypdfium2 as pdfium
import pytesseract
import pytest
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.core.config import Settings
from app.services.llm.base import assert_text_only_payload
from app.services.parsing import (
    DocumentParseError,
    OCRPageResult,
    TesseractOCREngine,
    extract_pdf_pages_with_ocr,
    get_ocr_engine,
    parse_document,
    parse_image,
    parse_pdf,
    preprocess_image_for_ocr,
)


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

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "arial.ttf",
)


def _load_report_entry(filename: str) -> dict:
    gt = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    for entry in gt["reports"]:
        if entry["filename"] == filename:
            return entry
    raise KeyError(f"Report entry '{filename}' not found in ground_truth.json")


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for font_name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(font_name, size=size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _build_hybrid_pdf_with_raster_page(digital_lines: list[str], raster_png_bytes: bytes) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, invariant=1)
    page_width, page_height = A4

    pdf.setFont("Helvetica", 11)
    y = page_height - 60
    for line in digital_lines:
        pdf.drawString(50, y, line)
        y -= 18
    pdf.showPage()

    pdf.drawImage(
        ImageReader(io.BytesIO(raster_png_bytes)),
        0,
        0,
        width=page_width,
        height=page_height,
        preserveAspectRatio=True,
        anchor="c",
    )
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class _SpyOCREngine:
    def __init__(self, text_prefix: str = "Spy OCR") -> None:
        self.text_prefix = text_prefix
        self.calls: list[tuple[int, int]] = []

    @property
    def name(self) -> str:
        return "spy_ocr_engine"

    def extract_text(self, image: Image.Image) -> OCRPageResult:
        self.calls.append(image.size)
        return OCRPageResult(
            text=f"{self.text_prefix} call #{len(self.calls)}",
            engine_name=self.name,
            mean_confidence=0.99,
        )


def test_get_ocr_engine_factory_and_validation() -> None:
    default_engine = get_ocr_engine(Settings(_env_file=None))
    assert isinstance(default_engine, TesseractOCREngine)
    assert default_engine.languages == "eng+swa"
    assert default_engine.name == "tesseract_eng_swa"

    english_only = get_ocr_engine(Settings(_env_file=None, ocr_languages="eng"))
    assert isinstance(english_only, TesseractOCREngine)
    assert english_only.name == "tesseract_eng"

    with pytest.raises(ValueError, match="Unsupported OCR_ENGINE"):
        get_ocr_engine(Settings(_env_file=None, ocr_engine="cloud_vision"))

    for bad_languages in ("", "   ", "eng;rm -rf /", "eng+"):
        with pytest.raises(ValueError, match="OCR_LANGUAGES"):
            get_ocr_engine(Settings(_env_file=None, ocr_languages=bad_languages))


def test_swappable_custom_ocr_engine_works_for_images_and_scanned_pdfs() -> None:
    spy_engine = _SpyOCREngine(text_prefix="Facility: Uyole Health Centre\nOrganism: E. coli")

    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    parsed_img = parse_document(
        png_bytes,
        filename="en_scanned_slip.png",
        content_type="image/png",
        ocr_engine=spy_engine,
    )
    assert parsed_img.parser_used == "image_ocr"
    assert parsed_img.ocr_used is True
    assert parsed_img.ocr_engine == "spy_ocr_engine"
    assert "call #1" in parsed_img.text
    assert len(spy_engine.calls) == 1

    pdf_bytes = (REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()
    parsed_pdf = parse_document(
        pdf_bytes,
        filename="sw_scanned_report.pdf",
        content_type="application/pdf",
        ocr_engine=spy_engine,
    )
    assert parsed_pdf.parser_used == "pdf_ocr"
    assert parsed_pdf.ocr_used is True
    assert parsed_pdf.ocr_engine == "spy_ocr_engine"
    assert "call #2" in parsed_pdf.text
    assert len(spy_engine.calls) == 2


def test_ocr_en_scanned_png_fixture_recovers_core_clinical_fields() -> None:
    entry = _load_report_entry("en_scanned_slip.png")
    expected = entry["records"][0]
    raw_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="en_scanned_slip.png",
        content_type="image/png",
    )

    assert parsed.parser_used == "image_ocr"
    assert parsed.page_count == 1
    assert parsed.ocr_used is True
    assert parsed.ocr_engine == "tesseract_eng_swa"
    assert parsed.requires_ocr is True
    assert parsed.pages_needing_ocr == [0]
    assert assert_text_only_payload(parsed.text) == parsed.text

    assert expected["facility"] in parsed.text
    assert expected["specimen"] in parsed.text
    assert expected["organism"] in parsed.text
    assert expected["antibiotic"] in parsed.text
    assert f"Result: {expected['result']}" in parsed.text
    assert expected["specimen_date"] in parsed.text

    mime_only = parse_document(raw_bytes, filename="camera_upload", content_type="image/png")
    assert mime_only.parser_used == "image_ocr"
    assert expected["organism"] in mime_only.text


def test_ocr_sw_phone_photo_jpg_fixture_recovers_core_clinical_fields() -> None:
    entry = _load_report_entry("sw_phone_photo_slip.jpg")
    expected = entry["records"][0]
    raw_bytes = (REPORTS_DIR / "sw_phone_photo_slip.jpg").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="sw_phone_photo_slip.jpg",
        content_type="image/jpeg",
    )

    assert parsed.parser_used == "image_ocr"
    assert parsed.page_count == 1
    assert parsed.ocr_used is True
    assert parsed.ocr_engine == "tesseract_eng_swa"
    assert assert_text_only_payload(parsed.text) == parsed.text

    assert expected["facility"] in parsed.text
    assert expected["specimen"] in parsed.text
    assert expected["organism"] in parsed.text
    assert expected["antibiotic"] in parsed.text
    assert f"Matokeo: {expected['result']}" in parsed.text
    assert expected["specimen_date"] in parsed.text

    jpeg_ext = parse_document(raw_bytes, filename="SLIP_PHOTO.JPEG")
    assert jpeg_ext.parser_used == "image_ocr"
    assert expected["organism"] in jpeg_ext.text


def test_ocr_sw_scanned_pdf_fixture_recovers_core_clinical_fields() -> None:
    entry = _load_report_entry("sw_scanned_report.pdf")
    expected = entry["records"][0]
    raw_bytes = (REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()

    parsed = parse_document(
        raw_bytes,
        filename="sw_scanned_report.pdf",
        content_type="application/pdf",
    )

    assert parsed.parser_used == "pdf_ocr"
    assert parsed.page_count == 1
    assert parsed.ocr_used is True
    assert parsed.ocr_engine == "tesseract_eng_swa"
    assert parsed.requires_ocr is True
    assert parsed.pages_needing_ocr == [0]
    assert assert_text_only_payload(parsed.text) == parsed.text

    assert expected["facility"] in parsed.text
    assert expected["specimen"] in parsed.text
    assert expected["organism"] in parsed.text
    assert expected["antibiotic"] in parsed.text
    assert f"Matokeo: {expected['result']}" in parsed.text
    assert expected["specimen_date"] in parsed.text


def test_ocr_hybrid_pdf_runs_ocr_only_on_scanned_pages_and_preserves_order() -> None:
    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    hybrid_bytes = _build_hybrid_pdf_with_raster_page(
        [
            "Facility: Iyunga Health Centre",
            "Organism: Escherichia coli",
            "Antibiotic: Nitrofurantoin",
            "Result: S",
            "Specimen Date: 2026-12-10",
        ],
        png_bytes,
    )

    parsed = parse_document(
        hybrid_bytes,
        filename="hybrid_weekly_report.pdf",
        content_type="application/pdf",
    )
    assert parsed.parser_used == "pdf_hybrid"
    assert parsed.page_count == 2
    assert parsed.requires_ocr is True
    assert parsed.pages_needing_ocr == [1]
    assert parsed.ocr_used is True
    assert parsed.ocr_engine == "tesseract_eng_swa"
    assert "Escherichia coli" in parsed.text
    assert "Nitrofurantoin" in parsed.text
    assert "Staphylococcus aureus" in parsed.text
    assert "Erythromycin" in parsed.text
    assert parsed.text.index("Escherichia coli") < parsed.text.index("Staphylococcus aureus")

    spy_engine = _SpyOCREngine(text_prefix="Scanned Page Two")
    parsed_spy = parse_pdf(hybrid_bytes, ocr_engine=spy_engine)
    assert len(spy_engine.calls) == 1
    assert "Escherichia coli" in parsed_spy.text
    assert "Scanned Page Two call #1" in parsed_spy.text


def test_preprocessing_handles_exif_rotation_transparency_and_dim_lighting() -> None:
    font = _load_font(28)

    upright = Image.new("RGB", (900, 320), (248, 248, 248))
    draw = ImageDraw.Draw(upright)
    draw.text((40, 60), "Facility: Ruanda Health Centre", fill=(20, 20, 20), font=font)
    draw.text((40, 125), "Organism: Escherichia coli", fill=(20, 20, 20), font=font)
    draw.text((40, 190), "Antibiotic: Ciprofloxacin  Result: R", fill=(20, 20, 20), font=font)

    # Rotate 90 degrees CCW and tag EXIF Orientation=6 (rotate 90 CW to restore upright).
    rotated_cw_tagged = upright.rotate(90, expand=True)
    exif = rotated_cw_tagged.getexif()
    exif[274] = 6
    exif_buf = io.BytesIO()
    rotated_cw_tagged.save(exif_buf, format="JPEG", exif=exif.tobytes(), quality=92)

    parsed_exif = parse_image(exif_buf.getvalue())
    assert "Ruanda Health Centre" in parsed_exif.text
    assert "Escherichia coli" in parsed_exif.text
    assert "Ciprofloxacin" in parsed_exif.text

    transparent = Image.new("RGBA", (900, 280), (0, 0, 0, 0))
    rgba_draw = ImageDraw.Draw(transparent)
    rgba_draw.text((40, 60), "Organism: Klebsiella pneumoniae", fill=(15, 15, 15, 255), font=font)
    rgba_draw.text((40, 130), "Antibiotic: Meropenem", fill=(15, 15, 15, 255), font=font)
    rgba_buf = io.BytesIO()
    transparent.save(rgba_buf, format="PNG")

    parsed_rgba = parse_image(rgba_buf.getvalue())
    assert "Klebsiella pneumoniae" in parsed_rgba.text
    assert "Meropenem" in parsed_rgba.text

    with Image.open(REPORTS_DIR / "en_scanned_slip.png") as source:
        dim = source.point(lambda pixel: int(pixel * 0.55))
        dim_buf = io.BytesIO()
        dim.save(dim_buf, format="PNG")
    parsed_dim = parse_image(dim_buf.getvalue())
    assert "Staphylococcus aureus" in parsed_dim.text
    assert "Erythromycin" in parsed_dim.text
    assert "2026-12-13" in parsed_dim.text


def test_parse_image_rejects_empty_corrupted_truncated_blank_and_oversized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(DocumentParseError) as empty_exc:
        parse_image(b"")
    assert empty_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as corrupt_exc:
        parse_image(b"not-an-image-at-all")
    assert corrupt_exc.value.error_code == "corrupted_file"

    jpg_bytes = (REPORTS_DIR / "sw_phone_photo_slip.jpg").read_bytes()
    with pytest.raises(DocumentParseError) as truncated_exc:
        parse_image(jpg_bytes[:120])
    assert truncated_exc.value.error_code == "corrupted_file"

    blank_img = Image.new("RGB", (400, 300), (255, 255, 255))
    blank_buf = io.BytesIO()
    blank_img.save(blank_buf, format="PNG")
    with pytest.raises(DocumentParseError) as blank_exc:
        parse_image(blank_buf.getvalue())
    assert blank_exc.value.error_code == "empty_file"

    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    with pytest.raises(DocumentParseError) as limit_exc:
        parse_document(
            png_bytes,
            filename="en_scanned_slip.png",
            content_type="image/png",
            max_ocr_pixels=100_000,
        )
    assert limit_exc.value.error_code == "file_limit_exceeded"

    def _raise_bomb(*_args: object, **_kwargs: object) -> None:
        raise Image.DecompressionBombError("Synthetic decompression bomb")

    monkeypatch.setattr(Image, "open", _raise_bomb)
    with pytest.raises(DocumentParseError) as bomb_exc:
        parse_image(png_bytes)
    assert bomb_exc.value.error_code == "file_limit_exceeded"


def test_pdf_ocr_enforces_page_and_pixel_caps_and_handles_invalid_inputs() -> None:
    scanned_pdf_bytes = (REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()

    with pytest.raises(DocumentParseError) as pixel_exc:
        parse_document(
            scanned_pdf_bytes,
            filename="sw_scanned_report.pdf",
            content_type="application/pdf",
            max_ocr_pixels=500_000,
        )
    assert pixel_exc.value.error_code == "file_limit_exceeded"

    # Build a 1-page PDF with oversized 60x60-inch page dimensions (> 25M pixels at 200 DPI).
    huge_pdf_buf = io.BytesIO()
    huge_pdf = canvas.Canvas(huge_pdf_buf, pagesize=(60 * 72, 60 * 72), invariant=1)
    huge_pdf.showPage()
    huge_pdf.save()
    with pytest.raises(DocumentParseError) as huge_page_exc:
        parse_pdf(huge_pdf_buf.getvalue())
    assert huge_page_exc.value.error_code == "file_limit_exceeded"

    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    two_page_pdf = _build_hybrid_pdf_with_raster_page(["Page 1 digital text only"], png_bytes)
    with pytest.raises(DocumentParseError) as max_pages_exc:
        parse_document(
            two_page_pdf,
            filename="two_pages.pdf",
            content_type="application/pdf",
            max_pdf_pages=1,
        )
    assert max_pages_exc.value.error_code == "file_limit_exceeded"

    assert extract_pdf_pages_with_ocr(scanned_pdf_bytes, []) == {}

    with pytest.raises(DocumentParseError) as empty_pdf_exc:
        extract_pdf_pages_with_ocr(b"", [0])
    assert empty_pdf_exc.value.error_code == "empty_file"

    with pytest.raises(DocumentParseError) as bad_pdf_exc:
        extract_pdf_pages_with_ocr(b"not-a-pdf", [0])
    assert bad_pdf_exc.value.error_code == "corrupted_file"

    with pytest.raises(DocumentParseError) as oob_exc:
        extract_pdf_pages_with_ocr(scanned_pdf_bytes, [5])
    assert oob_exc.value.error_code == "corrupted_file"


def test_tesseract_engine_sanitizes_errors_and_never_leaks_raw_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = TesseractOCREngine(languages="eng+swa")
    sample = preprocess_image_for_ocr(Image.new("RGB", (200, 100), (255, 255, 255)))

    def _raise_missing(*_args: object, **_kwargs: object) -> str:
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_string", _raise_missing)
    with pytest.raises(DocumentParseError) as missing_exc:
        engine.extract_text(sample)
    assert missing_exc.value.error_code == "ocr_unavailable"

    def _raise_timeout(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("Tesseract process timeout with Patient Secret Alpha")

    monkeypatch.setattr(pytesseract, "image_to_string", _raise_timeout)
    with pytest.raises(DocumentParseError) as timeout_exc:
        engine.extract_text(sample)
    assert timeout_exc.value.error_code == "ocr_timeout"
    assert "Patient Secret Alpha" not in str(timeout_exc.value)

    def _raise_tess_err(*_args: object, **_kwargs: object) -> str:
        raise pytesseract.TesseractError(1, "RAW_PATIENT_IDENTIFIER_SHOULD_NOT_LEAK")

    monkeypatch.setattr(pytesseract, "image_to_string", _raise_tess_err)
    with pytest.raises(DocumentParseError) as failed_exc:
        engine.extract_text(sample)
    assert failed_exc.value.error_code == "ocr_failed"
    assert "RAW_PATIENT_IDENTIFIER_SHOULD_NOT_LEAK" not in str(failed_exc.value)

    def _raise_runtime_err(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("Unexpected engine crash with SECRET_PATIENT_NAME")

    monkeypatch.setattr(pytesseract, "image_to_string", _raise_runtime_err)
    with pytest.raises(DocumentParseError) as runtime_exc:
        engine.extract_text(sample)
    assert runtime_exc.value.error_code == "ocr_failed"
    assert "SECRET_PATIENT_NAME" not in str(runtime_exc.value)

    sample.close()


def test_preprocessing_handles_16bit_transparency_cmyk_inverted_and_bad_exif(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    font = _load_font(28)
    base = Image.new("RGB", (620, 140), (255, 255, 255))
    ImageDraw.Draw(base).text((20, 40), "Organism: Escherichia coli", fill=(10, 10, 10), font=font)

    gray_l = base.convert("L")
    img_16bit = Image.new("I;16", base.size, 65535)
    src_px = gray_l.load()
    dst_px = img_16bit.load()
    for y in range(base.size[1]):
        for x in range(base.size[0]):
            dst_px[x, y] = src_px[x, y] * 257
    buf_16bit = io.BytesIO()
    img_16bit.save(buf_16bit, format="PNG")
    assert "Escherichia coli" in parse_image(buf_16bit.getvalue()).text

    gray_bytes = gray_l.tobytes()
    for mode_16bit, pack_fmt in (("I;16B", ">H"), ("I;16L", "<H")):
        raw_16bit = b"".join(struct.pack(pack_fmt, pixel * 257) for pixel in gray_bytes)
        endian_16bit = Image.frombytes(mode_16bit, base.size, raw_16bit)
        preprocessed_16bit = preprocess_image_for_ocr(endian_16bit)
        try:
            assert "Escherichia coli" in get_ocr_engine().extract_text(preprocessed_16bit).text
        finally:
            preprocessed_16bit.close()

    la_img = Image.new("La", (200, 100), (200, 255))
    preprocessed_la = preprocess_image_for_ocr(la_img)
    try:
        assert preprocessed_la.mode == "L"
        assert preprocessed_la.size == (200, 100)
    finally:
        preprocessed_la.close()

    rgb_trns = Image.new("RGB", base.size, (0, 0, 0))
    ImageDraw.Draw(rgb_trns).text(
        (20, 40), "Organism: Escherichia coli", fill=(15, 15, 15), font=font
    )
    buf_trns = io.BytesIO()
    rgb_trns.save(buf_trns, format="PNG", transparency=(0, 0, 0))
    assert "Escherichia coli" in parse_image(buf_trns.getvalue()).text

    rgba_src = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(rgba_src).text(
        (20, 40), "Organism: Escherichia coli", fill=(10, 10, 10, 255), font=font
    )
    pa_img = rgba_src.convert("P").convert("PA")
    pa_img.putalpha(rgba_src.getchannel("A"))
    preprocessed_pa = preprocess_image_for_ocr(pa_img)
    try:
        assert "Escherichia coli" in get_ocr_engine().extract_text(preprocessed_pa).text
    finally:
        preprocessed_pa.close()

    cmyk_buf = io.BytesIO()
    base.convert("CMYK").save(cmyk_buf, format="JPEG")
    assert "Escherichia coli" in parse_image(cmyk_buf.getvalue()).text

    one_bit_buf = io.BytesIO()
    base.convert("1").save(one_bit_buf, format="PNG")
    assert "Escherichia coli" in parse_image(one_bit_buf.getvalue()).text

    inverted = Image.new("RGB", base.size, (20, 20, 20))
    ImageDraw.Draw(inverted).text(
        (20, 40), "Organism: Escherichia coli", fill=(245, 245, 245), font=font
    )
    inv_buf = io.BytesIO()
    inverted.save(inv_buf, format="PNG")
    assert "Escherichia coli" in parse_image(inv_buf.getvalue()).text

    dim_buf = io.BytesIO()
    base.point(lambda p: int(p * 0.35)).save(dim_buf, format="PNG")
    assert "Escherichia coli" in parse_image(dim_buf.getvalue()).text

    black_buf = io.BytesIO()
    Image.new("RGB", (300, 150), (0, 0, 0)).save(black_buf, format="PNG")
    with pytest.raises(DocumentParseError) as black_exc:
        parse_image(black_buf.getvalue())
    assert black_exc.value.error_code == "empty_file"

    def _raise_bad_exif(_image: Image.Image) -> Image.Image:
        raise TypeError("Malformed EXIF rational tag")

    monkeypatch.setattr(ImageOps, "exif_transpose", _raise_bad_exif)
    normal_buf = io.BytesIO()
    base.save(normal_buf, format="PNG")
    assert "Escherichia coli" in parse_image(normal_buf.getvalue()).text


def test_ocr_config_validation_crafted_bombs_pdf_edge_cases_and_concurrency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    png_bytes = (REPORTS_DIR / "en_scanned_slip.png").read_bytes()
    jpg_bytes = (REPORTS_DIR / "sw_phone_photo_slip.jpg").read_bytes()
    scanned_pdf_bytes = (REPORTS_DIR / "sw_scanned_report.pdf").read_bytes()

    with pytest.raises(ValueError, match="timeout_seconds"):
        TesseractOCREngine(timeout_seconds=0)
    with pytest.raises(ValueError, match="max_pixels"):
        parse_image(png_bytes, max_pixels=0)
    with pytest.raises(ValueError, match="max_pages"):
        parse_pdf(scanned_pdf_bytes, max_pages=0)
    with pytest.raises(ValueError, match="DPI"):
        parse_pdf(scanned_pdf_bytes, ocr_dpi=0)
    with pytest.raises(ValueError, match="max_pixels"):
        extract_pdf_pages_with_ocr(scanned_pdf_bytes, [0], max_pixels=-1)

    def _make_png_header(width: int, height: int) -> bytes:
        def _chunk(chunk_type: bytes, data: bytes) -> bytes:
            crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
            return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(b"\x00" * 16))
            + _chunk(b"IEND", b"")
        )

    for dims in ((6000, 6000), (20000, 20000)):
        with pytest.raises(DocumentParseError) as bomb_exc:
            parse_image(_make_png_header(*dims))
        assert bomb_exc.value.error_code == "file_limit_exceeded"

    with pytest.raises(DocumentParseError) as dpi_exc:
        parse_pdf(scanned_pdf_bytes, ocr_dpi=600)
    assert dpi_exc.value.error_code == "file_limit_exceeded"

    mixed_buf = io.BytesIO()
    mixed_pdf = canvas.Canvas(mixed_buf, pagesize=A4, invariant=1)
    mixed_pdf.drawImage(
        ImageReader(io.BytesIO(png_bytes)),
        0,
        0,
        width=A4[0],
        height=A4[1],
        preserveAspectRatio=True,
        anchor="c",
    )
    mixed_pdf.showPage()
    mixed_pdf.setPageSize(landscape(A4))
    mixed_pdf.drawImage(
        ImageReader(io.BytesIO(jpg_bytes)),
        0,
        0,
        width=landscape(A4)[0],
        height=landscape(A4)[1],
        preserveAspectRatio=True,
        anchor="c",
    )
    mixed_pdf.showPage()
    mixed_pdf.save()
    parsed_mixed = parse_pdf(mixed_buf.getvalue())
    assert parsed_mixed.page_count == 2
    assert "Staphylococcus aureus" in parsed_mixed.text
    assert "Klebsiella pneumoniae" in parsed_mixed.text

    reader = PdfReader(io.BytesIO(scanned_pdf_bytes))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    writer.encrypt(user_password="", owner_password="hospital-owner-lock")
    enc_buf = io.BytesIO()
    writer.write(enc_buf)
    parsed_owner_locked = parse_pdf(enc_buf.getvalue())
    assert parsed_owner_locked.parser_used == "pdf_ocr"
    assert "Proteus mirabilis" in parsed_owner_locked.text

    class _BrokenPagePdfDoc:
        def __init__(self, _raw: bytes) -> None:
            self.closed = False

        def __len__(self) -> int:
            return 2

        def __getitem__(self, index: int) -> object:
            raise pdfium.PdfiumError(f"Broken page object {index}")

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(pdfium, "PdfDocument", _BrokenPagePdfDoc)
    with pytest.raises(DocumentParseError) as corrupt_page_exc:
        extract_pdf_pages_with_ocr(scanned_pdf_bytes, [1])
    assert corrupt_page_exc.value.error_code == "corrupted_file"
    monkeypatch.undo()

    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    isolated_tmp = tmp_path / "ocr_tmp"
    isolated_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(isolated_tmp))
    for env_key in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(env_key, str(isolated_tmp))

    temp_dir = tempfile.gettempdir()
    assert Path(temp_dir) == isolated_tmp
    before_tmp = set(os.listdir(temp_dir))

    def _run_concurrent(index: int) -> str:
        payload, name = [
            (png_bytes, "a.png"),
            (jpg_bytes, "b.jpg"),
            (scanned_pdf_bytes, "c.pdf"),
        ][index % 3]
        return parse_document(payload, filename=name).text

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        outputs = list(executor.map(_run_concurrent, range(6)))

    assert all(text.strip() for text in outputs)
    assert os.environ.get("OMP_THREAD_LIMIT") == "1"
    assert (set(os.listdir(temp_dir)) - before_tmp) == set()


def test_local_ocr_makes_zero_external_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Local OCR must never make external network calls.")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)

    for filename, content_type in (
        ("en_scanned_slip.png", "image/png"),
        ("sw_phone_photo_slip.jpg", "image/jpeg"),
        ("sw_scanned_report.pdf", "application/pdf"),
    ):
        parsed = parse_document(
            (REPORTS_DIR / filename).read_bytes(),
            filename=filename,
            content_type=content_type,
        )
        assert parsed.ocr_used is True
        assert parsed.text.strip() != ""
