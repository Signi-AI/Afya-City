import io
import math
import os
import re
import threading
from dataclasses import dataclass
from typing import Protocol

import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageChops, ImageFilter, ImageOps, UnidentifiedImageError

from app.core.config import Settings, get_settings
from app.services.parsing.base import DocumentParseError, ParsedDocument, normalize_text_block

# Exclude pipe so Tesseract does not misread sans-serif "I" (Intermediate) or table borders as "|".
DEFAULT_TESSERACT_CONFIG = "--oem 1 --psm 6 -c tessedit_char_blacklist=|"
DEFAULT_OCR_TIMEOUT_SECONDS = 30.0

_OCR_LANGUAGE_RE = re.compile(r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$")
_OMP_ENV_LOCK = threading.Lock()
_SOFT_WHITE_RATIO = 0.54
_DESKEW_MAX_ANGLE_DEGREES = 4.0
_DESKEW_STEP_DEGREES = 0.5
_DESKEW_MIN_IMPROVEMENT = 1.02


def _ensure_tesseract_omp_thread_limit() -> None:
    if os.environ.get("OMP_THREAD_LIMIT"):
        return
    # Cap OpenMP threads per Tesseract subprocess to prevent CPU thrashing under concurrent OCR.
    with _OMP_ENV_LOCK:
        if not os.environ.get("OMP_THREAD_LIMIT"):
            os.environ["OMP_THREAD_LIMIT"] = "1"


_ensure_tesseract_omp_thread_limit()


@dataclass(slots=True)
class OCRPageResult:
    text: str
    engine_name: str
    mean_confidence: float | None = None


class OCREngine(Protocol):
    @property
    def name(self) -> str: ...

    def extract_text(self, image: Image.Image) -> OCRPageResult: ...


def _validate_ocr_languages(languages: str) -> str:
    cleaned = languages.strip()
    if not cleaned or not _OCR_LANGUAGE_RE.fullmatch(cleaned):
        raise ValueError(
            "OCR_LANGUAGES must be a '+'-separated list of language codes (e.g. 'eng+swa')."
        )
    return cleaned


def _format_tesseract_engine_name(languages: str) -> str:
    parts = [part.strip().lower() for part in languages.split("+") if part.strip()]
    return f"tesseract_{'_'.join(parts)}"


class TesseractOCREngine:
    def __init__(
        self,
        *,
        languages: str = "eng+swa",
        config: str = DEFAULT_TESSERACT_CONFIG,
        timeout_seconds: float = DEFAULT_OCR_TIMEOUT_SECONDS,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("OCR timeout_seconds must be positive.")
        self.languages = _validate_ocr_languages(languages)
        self.config = config
        self.timeout_seconds = timeout_seconds
        self._name = _format_tesseract_engine_name(self.languages)

    @property
    def name(self) -> str:
        return self._name

    def extract_text(self, image: Image.Image) -> OCRPageResult:
        _ensure_tesseract_omp_thread_limit()
        try:
            raw_text = pytesseract.image_to_string(
                image,
                lang=self.languages,
                config=self.config,
                timeout=self.timeout_seconds,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise DocumentParseError(
                "ocr_unavailable",
                "Local OCR engine is not available on the server.",
            ) from exc
        except (pytesseract.TesseractError, OSError, ValueError) as exc:
            raise DocumentParseError(
                "ocr_failed",
                "Local OCR engine failed while processing image.",
            ) from exc
        except RuntimeError as exc:
            if "timeout" in str(exc).lower():
                raise DocumentParseError(
                    "ocr_timeout",
                    "Local OCR processing timed out.",
                ) from exc
            raise DocumentParseError(
                "ocr_failed",
                "Local OCR engine failed while processing image.",
            ) from exc

        return OCRPageResult(
            text=normalize_text_block(raw_text),
            engine_name=self.name,
        )


def get_ocr_engine(settings: Settings | None = None) -> OCREngine:
    active_settings = settings or get_settings()
    engine_key = active_settings.ocr_engine.strip().lower()

    if engine_key == "tesseract":
        return TesseractOCREngine(languages=active_settings.ocr_languages)

    raise ValueError(
        f"Unsupported OCR_ENGINE '{active_settings.ocr_engine}'. Supported engines: tesseract."
    )


def _validate_image_dimensions(width: int, height: int, max_pixels: int) -> None:
    if max_pixels <= 0:
        raise ValueError("OCR max_pixels must be positive.")
    if width <= 0 or height <= 0:
        raise DocumentParseError("corrupted_file", "Image has invalid dimensions.")
    pixel_count = width * height
    if pixel_count > max_pixels:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"Image has {pixel_count} pixels, exceeding limit of {max_pixels}.",
        )


def _histogram_percentile(histogram: list[int], total: int, fraction: float) -> int:
    if total <= 0:
        return 0
    target = total * fraction
    cumulative = 0
    for intensity, count in enumerate(histogram):
        cumulative += count
        if cumulative >= target:
            return intensity
    return 255


def _compute_otsu_threshold(gray: Image.Image) -> int:
    histogram = gray.histogram()
    total = sum(histogram)
    if total == 0:
        return 128

    sum_all = sum(intensity * count for intensity, count in enumerate(histogram))
    sum_background = 0
    weight_background = 0
    best_variance = -1.0
    best_threshold = 128

    for threshold in range(256):
        weight_background += histogram[threshold]
        if weight_background == 0:
            continue
        weight_foreground = total - weight_background
        if weight_foreground == 0:
            break
        sum_background += threshold * histogram[threshold]
        mean_background = sum_background / weight_background
        mean_foreground = (sum_all - sum_background) / weight_foreground
        between_variance = (
            weight_background * weight_foreground * (mean_background - mean_foreground) ** 2
        )
        if between_variance > best_variance:
            best_variance = between_variance
            best_threshold = threshold

    return best_threshold


def _close_if_intermediate(
    candidate: Image.Image,
    keep: Image.Image,
    original: Image.Image,
) -> None:
    if candidate is not keep and candidate is not original:
        candidate.close()


def _safe_exif_transpose(image: Image.Image) -> Image.Image:
    try:
        transposed = ImageOps.exif_transpose(image)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        ZeroDivisionError,
    ):
        return image.copy()
    return image.copy() if transposed is image else transposed


def _normalize_high_bit_depth(image: Image.Image) -> Image.Image:
    if image.mode.startswith("I;16"):
        int_image = image.convert("I")
        try:
            scaled = int_image.point(lambda pixel: pixel * (1.0 / 256.0))
            try:
                return scaled.convert("L")
            finally:
                scaled.close()
        finally:
            int_image.close()

    if image.mode in ("I", "F"):
        lo, hi = image.getextrema()
        if hi > lo:
            span = float(hi - lo)
            scaled = image.point(lambda pixel: (pixel - lo) * 255.0 / span)
            try:
                return scaled.convert("L")
            finally:
                scaled.close()
        fill = int(max(0.0, min(255.0, float(lo))))
        return Image.new("L", image.size, fill)

    return image


def _flatten_alpha_to_white(image: Image.Image) -> Image.Image:
    has_transparency = (
        image.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in image.info
    )
    if not has_transparency:
        return image

    source = image
    unpremultiplied: Image.Image | None = None
    if image.mode == "La":
        unpremultiplied = image.convert("LA")
        source = unpremultiplied

    try:
        rgba = source if source.mode == "RGBA" else source.convert("RGBA")
        try:
            alpha = rgba.getchannel("A")
            try:
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=alpha)
                return background
            finally:
                alpha.close()
        finally:
            if rgba is not source:
                rgba.close()
    finally:
        if unpremultiplied is not None:
            unpremultiplied.close()


def _normalize_polarity(gray: Image.Image) -> Image.Image:
    histogram = gray.histogram()
    total = sum(histogram)
    median = _histogram_percentile(histogram, total, 0.50)
    if median >= 110:
        return gray

    dark_tail = _histogram_percentile(histogram, total, 0.005)
    bright_tail = _histogram_percentile(histogram, total, 0.995)
    if bright_tail - median < 40:
        bright_tail = _histogram_percentile(histogram, total, 0.9995)

    bright_span = bright_tail - median
    dark_span = median - dark_tail
    if bright_span >= 40 and bright_span > dark_span * 2:
        return ImageOps.invert(gray)
    return gray


def _crop_dark_border(gray: Image.Image) -> Image.Image:
    width, height = gray.size
    if width < 100 or height < 100:
        return gray

    step_x = max(1, width // 50)
    step_y = max(1, height // 50)
    border_samples = [gray.getpixel((x, 2)) for x in range(0, width, step_x)]
    border_samples.extend(gray.getpixel((x, height - 3)) for x in range(0, width, step_x))
    border_samples.extend(gray.getpixel((2, y)) for y in range(0, height, step_y))
    border_samples.extend(gray.getpixel((width - 3, y)) for y in range(0, height, step_y))

    center = gray.crop((width // 4, height // 4, (3 * width) // 4, (3 * height) // 4))
    try:
        center_hist = center.histogram()
    finally:
        center.close()
    paper_p75 = _histogram_percentile(center_hist, sum(center_hist), 0.75)
    border_mean = sum(border_samples) / len(border_samples)
    if paper_p75 - border_mean < 40:
        return gray

    cutoff = int((border_mean + paper_p75) / 2)
    mask = gray.point(lambda pixel: 255 if pixel > cutoff else 0, mode="1")
    try:
        bbox = mask.getbbox()
    finally:
        mask.close()
    if not bbox:
        return gray

    cropped_width = bbox[2] - bbox[0]
    cropped_height = bbox[3] - bbox[1]
    if cropped_width < width * 0.4 or cropped_height < height * 0.4:
        return gray
    return gray.crop(bbox)


def _projection_variance(binary_image: Image.Image) -> float:
    width, height = binary_image.size
    data = binary_image.tobytes()
    row_sums = [sum(data[row * width : (row + 1) * width]) for row in range(height)]
    mean_sum = sum(row_sums) / height
    return sum((row_sum - mean_sum) ** 2 for row_sum in row_sums)


def _deskew_small_angle(gray: Image.Image) -> Image.Image:
    width, height = gray.size
    if width < 64 or height < 64:
        return gray

    scale = min(1.0, 500.0 / max(width, height))
    small = gray.resize(
        (max(1, int(width * scale)), max(1, int(height * scale))),
        Image.Resampling.BILINEAR,
    )
    try:
        threshold = _compute_otsu_threshold(small)
        binary = small.point(lambda pixel: 1 if pixel < threshold else 0, mode="L")
    finally:
        small.close()

    try:
        dark_pixels = sum(binary.tobytes())
        small_total = binary.size[0] * binary.size[1]
        if dark_pixels < 20 or dark_pixels > small_total * 0.95:
            return gray

        zero_score = _projection_variance(binary)
        best_angle = 0.0
        best_score = zero_score

        steps = int(round((2 * _DESKEW_MAX_ANGLE_DEGREES) / _DESKEW_STEP_DEGREES))
        for step_index in range(steps + 1):
            angle = round(-_DESKEW_MAX_ANGLE_DEGREES + step_index * _DESKEW_STEP_DEGREES, 2)
            if abs(angle) < 0.4:
                continue
            rotated = binary.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0)
            try:
                score = _projection_variance(rotated)
            finally:
                rotated.close()
            if score > best_score:
                best_score = score
                best_angle = angle

        if abs(best_angle) < 0.4 or best_score <= zero_score * _DESKEW_MIN_IMPROVEMENT:
            return gray
    finally:
        binary.close()

    histogram = gray.histogram()
    paper_fill = _histogram_percentile(histogram, sum(histogram), 0.90)
    return gray.rotate(best_angle, resample=Image.Resampling.BICUBIC, fillcolor=paper_fill)


def _flatten_background_illumination(gray: Image.Image) -> Image.Image:
    width, height = gray.size
    if width < 64 or height < 64:
        return gray
    background_small = gray.resize(
        (max(1, width // 16), max(1, height // 16)),
        Image.Resampling.BILINEAR,
    )
    try:
        dilated = background_small.filter(ImageFilter.MaxFilter(5))
        try:
            smoothed = dilated.filter(ImageFilter.GaussianBlur(2))
            try:
                background = smoothed.resize((width, height), Image.Resampling.BILINEAR)
            finally:
                smoothed.close()
        finally:
            dilated.close()
    finally:
        background_small.close()

    try:
        diff = ImageChops.subtract(background, gray)
        try:
            return ImageOps.invert(diff)
        finally:
            diff.close()
    finally:
        background.close()


def _apply_soft_contrast_stretch(gray: Image.Image) -> Image.Image:
    histogram = gray.histogram()
    total = sum(histogram)
    ink_level = _histogram_percentile(histogram, total, 0.005)
    paper_level = _histogram_percentile(histogram, total, 0.50)
    if paper_level - ink_level < 20:
        ink_level = _histogram_percentile(histogram, total, 0.0005)

    contrast = paper_level - ink_level
    if contrast < 20:
        return gray

    white_point = max(ink_level + 10, int(ink_level + contrast * _SOFT_WHITE_RATIO))
    span = float(white_point - ink_level)
    lookup_table = [
        0
        if pixel <= ink_level
        else (255 if pixel >= white_point else int((pixel - ink_level) * 255.0 / span))
        for pixel in range(256)
    ]
    return gray.point(lookup_table, mode="L")


def preprocess_image_for_ocr(
    image: Image.Image,
    *,
    max_pixels: int | None = None,
) -> Image.Image:
    effective_max_pixels = (
        max_pixels if max_pixels is not None else get_settings().ocr_max_image_pixels
    )
    if effective_max_pixels <= 0:
        raise ValueError("OCR max_pixels must be positive.")
    _validate_image_dimensions(image.size[0], image.size[1], effective_max_pixels)

    current = _safe_exif_transpose(image)
    for step in (
        _normalize_high_bit_depth,
        _flatten_alpha_to_white,
        lambda img: img if img.mode == "L" else ImageOps.grayscale(img),
        _crop_dark_border,
        _normalize_polarity,
        _deskew_small_angle,
        _flatten_background_illumination,
        _apply_soft_contrast_stretch,
    ):
        try:
            next_image = step(current)
        except Exception:
            if current is not image:
                current.close()
            raise
        _close_if_intermediate(current, next_image, image)
        current = next_image

    return current.copy() if current is image else current


def parse_image(
    raw_bytes: bytes,
    *,
    ocr_engine: OCREngine | None = None,
    max_pixels: int | None = None,
) -> ParsedDocument:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "Image file is empty.")

    effective_max_pixels = (
        max_pixels if max_pixels is not None else get_settings().ocr_max_image_pixels
    )
    if effective_max_pixels <= 0:
        raise ValueError("OCR max_pixels must be positive.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as image:
            _validate_image_dimensions(image.size[0], image.size[1], effective_max_pixels)
            image.load()
            preprocessed = preprocess_image_for_ocr(image, max_pixels=effective_max_pixels)
    except DocumentParseError:
        raise
    except Image.DecompressionBombError as exc:
        raise DocumentParseError(
            "file_limit_exceeded",
            f"Image exceeds maximum allowed pixel limit of {effective_max_pixels}.",
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise DocumentParseError(
            "corrupted_file",
            "Unable to decode image file.",
        ) from exc

    try:
        engine = ocr_engine or get_ocr_engine()
        page_result = engine.extract_text(preprocessed)
    finally:
        preprocessed.close()

    cleaned_text = normalize_text_block(page_result.text)
    if not cleaned_text:
        raise DocumentParseError(
            "empty_file",
            "Image contains no extractable text after OCR.",
        )

    paragraphs = [line for line in cleaned_text.splitlines() if line]
    return ParsedDocument(
        parser_used="image_ocr",
        text=cleaned_text,
        paragraphs=paragraphs,
        page_count=1,
        row_count=0,
        ocr_used=True,
        ocr_engine=page_result.engine_name,
        requires_ocr=True,
        pages_needing_ocr=[0],
    )


def extract_pdf_pages_with_ocr(
    raw_bytes: bytes,
    page_indices: list[int],
    *,
    ocr_engine: OCREngine | None = None,
    dpi: int | None = None,
    max_pages: int | None = None,
    max_pixels: int | None = None,
) -> dict[int, str]:
    if not raw_bytes:
        raise DocumentParseError("empty_file", "PDF file is empty.")
    if not page_indices:
        return {}

    active_settings = get_settings()
    effective_dpi = dpi if dpi is not None else active_settings.ocr_pdf_dpi
    effective_max_pages = max_pages if max_pages is not None else active_settings.ocr_max_pdf_pages
    effective_max_pixels = (
        max_pixels if max_pixels is not None else active_settings.ocr_max_image_pixels
    )
    if effective_dpi <= 0:
        raise ValueError("OCR PDF DPI must be positive.")
    if effective_max_pages <= 0:
        raise ValueError("OCR max_pages must be positive.")
    if effective_max_pixels <= 0:
        raise ValueError("OCR max_pixels must be positive.")

    try:
        pdf_doc = pdfium.PdfDocument(raw_bytes)
    except (pdfium.PdfiumError, OSError, ValueError) as exc:
        raise DocumentParseError(
            "corrupted_file",
            "Unable to render PDF document for OCR.",
        ) from exc

    extracted_pages: dict[int, str] = {}
    try:
        try:
            total_pages = len(pdf_doc)
        except (pdfium.PdfiumError, OSError, ValueError) as exc:
            raise DocumentParseError(
                "corrupted_file",
                "Unable to read PDF page count for OCR.",
            ) from exc

        if total_pages == 0:
            raise DocumentParseError("empty_file", "PDF document contains no pages.")
        if total_pages > effective_max_pages:
            raise DocumentParseError(
                "file_limit_exceeded",
                f"PDF has {total_pages} pages, exceeding limit of {effective_max_pages}.",
            )

        unique_indices = list(dict.fromkeys(page_indices))
        for page_index in unique_indices:
            if page_index < 0 or page_index >= total_pages:
                raise DocumentParseError(
                    "corrupted_file",
                    f"Requested OCR page index {page_index} is out of bounds.",
                )

        engine = ocr_engine or get_ocr_engine()
        scale = effective_dpi / 72.0

        for page_index in unique_indices:
            page = None
            try:
                page = pdf_doc[page_index]
                width_pts, height_pts = page.get_size()
                estimated_width = math.ceil(width_pts * scale)
                estimated_height = math.ceil(height_pts * scale)
                _validate_image_dimensions(estimated_width, estimated_height, effective_max_pixels)

                bitmap = page.render(scale=scale)
                try:
                    pil_image = bitmap.to_pil()
                    try:
                        preprocessed = preprocess_image_for_ocr(
                            pil_image,
                            max_pixels=effective_max_pixels,
                        )
                        try:
                            page_result = engine.extract_text(preprocessed)
                            extracted_pages[page_index] = page_result.text
                        finally:
                            preprocessed.close()
                    finally:
                        pil_image.close()
                finally:
                    bitmap.close()
            except DocumentParseError:
                raise
            except (pdfium.PdfiumError, OSError, ValueError) as exc:
                raise DocumentParseError(
                    "corrupted_file",
                    f"Failed to render PDF page {page_index + 1} for OCR.",
                ) from exc
            finally:
                if page is not None:
                    page.close()
    finally:
        pdf_doc.close()

    return extracted_pages
