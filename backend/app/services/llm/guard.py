import re
from urllib.parse import unquote

DATA_URI_RE = re.compile(
    r"data:[ \t]*(?:(?:image|audio|video)/[a-z0-9.+-]+|application/(?:pdf|octet-stream))"
    r"(?:[ \t\r\n]*;[ \t\r\n]*[^,;]{1,64})*[ \t\r\n]*,",
    re.IGNORECASE,
)
BASE64_MEDIA_HEADER_RE = re.compile(
    r"(?:^|[\s\"':,])"
    r"(?:iVBORw0KGg[o-r]|JVBERi0|R0lGOD[ld]h|/9j/[A-Za-z0-9+/]|UEsDB|SUkqAA|TU0AKg|"
    r"UklGR[A-Za-z0-9+/]{6}XRUJQ)"
    r"[A-Za-z0-9+/=]{16,}"
)
BASE64_LINE_WRAP_RE = re.compile(r"(?<=[A-Za-z0-9+/=])\r?\n(?=[A-Za-z0-9+/=])")
MULTIMODAL_MEDIA_KEY_RE = re.compile(
    r"""["'](?:image_url|input_image|input_file|input_audio|file_data)["']\s*:""",
    re.IGNORECASE,
)
WEBP_MAGIC_RE = re.compile(r"RIFF.{4}WEBP", re.DOTALL)
BINARY_MAGIC_MARKERS = (
    "%PDF-",
    "\x89PNG",
    "\xff\xd8\xff",
    "GIF87a",
    "GIF89a",
    "PK\x03\x04",
)


class TextOnlyPayloadError(ValueError):
    pass


def assert_text_only_payload(payload: object) -> str:
    # Hard privacy boundary: no raw files, images, PDFs, or multimodal blocks may reach any LLM.
    if not isinstance(payload, str):
        raise TextOnlyPayloadError(
            "LLM payload must be plain text; binary or media inputs are forbidden."
        )
    if not payload.strip():
        raise TextOnlyPayloadError("LLM payload must be non-empty plain text.")
    if "\x00" in payload:
        raise TextOnlyPayloadError(
            "Null bytes detected; refusing to send binary content to external LLM."
        )
    if any(marker in payload for marker in BINARY_MAGIC_MARKERS):
        raise TextOnlyPayloadError(
            "Binary file header detected; refusing to send raw file to external LLM."
        )
    if WEBP_MAGIC_RE.search(payload):
        raise TextOnlyPayloadError(
            "WebP image header detected; refusing to send image to external LLM."
        )
    if DATA_URI_RE.search(payload):
        raise TextOnlyPayloadError(
            "Embedded image or PDF data URIs cannot be sent to external LLMs."
        )
    if "data%3a" in payload.lower() and DATA_URI_RE.search(unquote(payload)):
        raise TextOnlyPayloadError(
            "URL-encoded image or PDF data URIs cannot be sent to external LLMs."
        )
    unwrapped = BASE64_LINE_WRAP_RE.sub("", payload)
    if BASE64_MEDIA_HEADER_RE.search(unwrapped):
        raise TextOnlyPayloadError(
            "Base64-encoded image or document payload detected; only plain text is allowed."
        )
    if MULTIMODAL_MEDIA_KEY_RE.search(payload):
        raise TextOnlyPayloadError(
            "Multimodal media keys (image_url/input_image/input_file/file_data) are forbidden."
        )
    return payload
