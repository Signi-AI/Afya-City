import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.services.llm.guard import assert_text_only_payload
from app.services.parsing.base import (
    ParsedDocument,
    ParsedRow,
    format_row_as_text,
    normalize_header_key,
    resolve_canonical_header,
)
from app.services.pii.hashing import (
    LAB_HASH_TOKEN_RE,
    format_lab_hash_token,
    resolve_pii_hash_salt,
)
from app.services.pii.patterns import (
    ADDRESS_LABEL_RE,
    ALL_CAPS_NON_NAME_WORDS,
    ALL_CAPS_RUN_RE,
    ANCHORED_PERSON_LABEL_RE,
    CLINICAL_AND_FACILITY_ALLOWLIST,
    CLINICAL_CANONICAL_FIELDS,
    EMAIL_LABEL_RE,
    EXTRA_PII_HEADER_ALIASES,
    FACILITY_HINT_TERMS,
    FACILITY_MODIFIER_TERMS,
    FACILITY_NOUN_TERMS,
    ID_NUMBER_LABEL_RE,
    LAB_NUMBER_LABEL_RE,
    NAME_PARTICLE_WORDS,
    NON_PATIENT_ADDRESS_PREFIXES,
    NON_PERSON_NAME_PREFIXES,
    NORMALIZED_BOUNDARY_LABELS,
    NULL_VALUE_SENTINELS,
    PHONE_LABEL_RE,
    PII_CANONICAL_TO_CATEGORY,
    PII_CATEGORY_ORDER,
    PII_CATEGORY_TO_TOKEN,
    PROTECTED_TOKEN_RE,
    REDACTED_ADDRESS_TOKEN,
    REDACTED_EMAIL_TOKEN,
    REDACTED_ID_TOKEN,
    REDACTED_PERSON_TOKEN,
    REDACTED_PHONE_TOKEN,
    SPACE_LAB_NUMBER_LABEL_RE,
    STRICT_PERSON_LABEL_RE,
    SWAHILI_POSSESSIVE_PREFIXES,
    TITLE_CASE_RUN_RE,
    TITLED_PERSON_RE,
    UNLABELLED_EMAIL_RE,
    UNLABELLED_LAB_ID_RE,
    UNLABELLED_NHIF_RE,
    UNLABELLED_NIDA_RE,
    UNLABELLED_PO_BOX_RE,
    UNLABELLED_TZ_PHONE_RE,
)

SCRUB_REPORT_SCHEMA_VERSION = "1.0"
_OCR_TRAILING_NOISE_CHARS = " \t}]):;,"
_DIGIT_ONLY_RE = re.compile(r"\d")
_ISO_DATE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}$")
_LABEL_PUNCT_BEFORE_TOKEN_RE = re.compile(r"^[.\-][ \t]*\[(?:REDACTED_|LAB_HASH:)")
_PRECEDING_SINGLE_SPACE_WORD_RE = re.compile(r"(?:^|[^A-Za-z\-])([A-Za-z][A-Za-z\-]*)[ \t]$")


@dataclass(slots=True)
class ScrubResult:
    scrubbed_text: str
    scrub_report: dict[str, Any]
    redaction_counts: dict[str, int]
    lab_hashes_generated: int
    total_redactions: int


class _ScrubContext:
    def __init__(self, salt: str) -> None:
        self.salt = salt
        self.redaction_counts: dict[str, int] = {
            category: 0 for category in PII_CATEGORY_ORDER
        }
        self.lab_hashes_generated = 0
        self.known_lab_hashes: dict[str, str] = {}
        self.known_person_names: set[str] = set()

    def hash_lab_value(self, raw_value: str) -> str:
        cleaned = raw_value.strip(_OCR_TRAILING_NOISE_CHARS).strip()
        if not cleaned or _is_null_sentinel(cleaned) or LAB_HASH_TOKEN_RE.fullmatch(cleaned):
            return raw_value
        token = format_lab_hash_token(cleaned, self.salt)
        self.redaction_counts["lab_number"] += 1
        self.lab_hashes_generated += 1
        if _is_distinctive_lab_id(cleaned):
            self.known_lab_hashes[cleaned] = token
        return token

    def record_redaction(self, category: str, raw_value: str | None = None) -> str:
        self.redaction_counts[category] += 1
        if category == "person" and raw_value:
            cleaned = raw_value.strip(_OCR_TRAILING_NOISE_CHARS).strip()
            if _is_distinctive_person_name(cleaned):
                self.known_person_names.add(cleaned)
        return PII_CATEGORY_TO_TOKEN[category]


def _is_null_sentinel(value: str) -> bool:
    return value.strip().lower() in NULL_VALUE_SENTINELS


def _is_distinctive_lab_id(value: str) -> bool:
    if len(value) < 5 or _ISO_DATE_RE.fullmatch(value):
        return False
    has_letter = any(ch.isalpha() for ch in value)
    has_digit = any(ch.isdigit() for ch in value)
    if has_letter and has_digit:
        return True
    return has_digit and len(value) >= 6


def _is_distinctive_person_name(value: str) -> bool:
    if len(value) < 4 or _is_allowlisted_phrase(value):
        return False
    words = [word for word in value.split() if _normalize_word(word)]
    if len(words) >= 2:
        return True
    return len(words) == 1 and len(words[0]) >= 5 and not _is_allowlisted_word(words[0])


def _normalize_word(word: str) -> str:
    return word.strip(".,;:()[]{}'\"`’").lower()


def _is_allowlisted_word(word: str) -> bool:
    normalized = _normalize_word(word)
    if not normalized:
        return True
    if normalized in CLINICAL_AND_FACILITY_ALLOWLIST:
        return True
    if "-" in normalized:
        parts = [part for part in normalized.split("-") if part]
        if parts and all(part in CLINICAL_AND_FACILITY_ALLOWLIST for part in parts):
            return True
    return False


def _is_allowlisted_phrase(text: str) -> bool:
    words = [word for word in text.split() if _normalize_word(word)]
    if not words:
        return True
    return all(_is_allowlisted_word(word) for word in words)


def _looks_like_facility_or_clinical(value: str) -> bool:
    words = [_normalize_word(word) for word in value.split()]
    non_empty = [word for word in words if word]
    if not non_empty:
        return True
    if any(word in FACILITY_HINT_TERMS for word in non_empty):
        return True
    return all(_is_allowlisted_word(word) for word in non_empty)


def _resolve_pii_canonical_field(header: str) -> str | None:
    canonical = resolve_canonical_header(header)
    if canonical is not None:
        return canonical
    normalized = normalize_header_key(header)
    direct = EXTRA_PII_HEADER_ALIASES.get(normalized)
    if direct is not None:
        return direct
    stripped = re.sub(r"\s*\(\d+\)$", "", header).strip()
    if stripped and stripped != header.strip():
        return EXTRA_PII_HEADER_ALIASES.get(normalize_header_key(stripped))
    return None


def _protected_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in PROTECTED_TOKEN_RE.finditer(text)]


def _overlaps_protected(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    for span_start, span_end in spans:
        if start < span_end and end > span_start:
            return True
    return False


def _replace_outside_protected(
    text: str,
    pattern: re.Pattern[str],
    replacer: Any,
) -> str:
    protected = _protected_spans(text)
    if not protected:
        return pattern.sub(replacer, text)

    def _guarded(match: re.Match[str]) -> str:
        if _overlaps_protected(match.start(), match.end(), protected):
            return match.group(0)
        return replacer(match)

    return pattern.sub(_guarded, text)


def _is_valid_tz_phone_match(candidate: str) -> bool:
    if candidate.count("O") > 2:
        return False
    normalized = candidate.replace("O", "0")
    digits = "".join(_DIGIT_ONLY_RE.findall(normalized))
    if normalized.startswith("00255"):
        digits = digits[2:]
    if digits.startswith("255"):
        remainder = digits[3:]
        if remainder.startswith("0") and len(remainder) == 10 and remainder[1] in ("6", "7"):
            return True
        if len(remainder) == 9 and remainder[0] in ("6", "7"):
            return True
        return len(remainder) == 9 and remainder[0] == "2" and remainder[1] in "2345678"
    return len(digits) == 10 and digits[0] == "0" and digits[1] in ("6", "7")


def _hash_lab_value_or_list(cleaned: str, ctx: _ScrubContext) -> str:
    if "," in cleaned:
        parts = [part.strip(_OCR_TRAILING_NOISE_CHARS).strip() for part in cleaned.split(",")]
        if (
            len(parts) >= 2
            and all(
                part
                and not _is_null_sentinel(part)
                and any(ch.isalnum() for ch in part)
                and not PROTECTED_TOKEN_RE.search(part)
                for part in parts
            )
        ):
            return ", ".join(ctx.hash_lab_value(part) for part in parts)
    return ctx.hash_lab_value(cleaned)


def _scrub_lab_numbers_in_text(text: str, ctx: _ScrubContext) -> str:
    def _replace_labelled_lab(match: re.Match[str]) -> str:
        raw_value = match.group("value")
        cleaned = raw_value.strip(_OCR_TRAILING_NOISE_CHARS).strip()
        if not cleaned or _is_null_sentinel(cleaned) or PROTECTED_TOKEN_RE.search(cleaned):
            return match.group(0)
        if not any(ch.isalnum() for ch in cleaned):
            return match.group(0)
        token = _hash_lab_value_or_list(cleaned, ctx)
        return f"{match.group('prefix')}{token}"

    text = _replace_outside_protected(text, LAB_NUMBER_LABEL_RE, _replace_labelled_lab)
    text = _replace_outside_protected(text, SPACE_LAB_NUMBER_LABEL_RE, _replace_labelled_lab)

    def _replace_unlabelled_lab(match: re.Match[str]) -> str:
        raw_value = match.group(0)
        if not any(ch.isdigit() for ch in raw_value):
            return raw_value
        return ctx.hash_lab_value(raw_value)

    text = _replace_outside_protected(text, UNLABELLED_LAB_ID_RE, _replace_unlabelled_lab)
    return text


def _scrub_known_lab_ids(text: str, ctx: _ScrubContext) -> str:
    if not ctx.known_lab_hashes:
        return text
    ordered_ids = sorted(ctx.known_lab_hashes.keys(), key=len, reverse=True)
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])(?:"
        + "|".join(re.escape(item) for item in ordered_ids)
        + r")(?![A-Za-z0-9_])",
        re.IGNORECASE,
    )
    lookup = {key.upper(): value for key, value in ctx.known_lab_hashes.items()}

    def _replace_known(match: re.Match[str]) -> str:
        token = lookup[match.group(0).upper()]
        ctx.redaction_counts["lab_number"] += 1
        ctx.lab_hashes_generated += 1
        return token

    return _replace_outside_protected(text, pattern, _replace_known)


def _scrub_known_person_names(text: str, ctx: _ScrubContext) -> str:
    if not ctx.known_person_names:
        return text
    ordered_names = sorted(ctx.known_person_names, key=len, reverse=True)
    known_name_re = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(name) for name in ordered_names) + r")(?!\w)",
        re.IGNORECASE,
    )

    def _replace_known_name(_match: re.Match[str]) -> str:
        ctx.redaction_counts["person"] += 1
        return REDACTED_PERSON_TOKEN

    return _replace_outside_protected(text, known_name_re, _replace_known_name)


def _resweep_known_pii(text: str, ctx: _ScrubContext) -> str:
    if not text or PROTECTED_TOKEN_RE.fullmatch(text.strip()):
        return text
    updated = _scrub_known_lab_ids(text, ctx)
    return _scrub_known_person_names(updated, ctx)


def _preceding_single_space_word(text: str, start_pos: int) -> str | None:
    if start_pos <= 1:
        return None
    match = _PRECEDING_SINGLE_SPACE_WORD_RE.search(text[:start_pos])
    if match is None:
        return None
    return match.group(1).lower()


def _is_compound_non_pii_label(match: re.Match[str], category: str) -> bool:
    prev_word = _preceding_single_space_word(match.string, match.start())
    if prev_word is None:
        return False
    label = match.group("label").strip().lower()
    if category == "person":
        if label == "name":
            return prev_word in NON_PERSON_NAME_PREFIXES
        if label == "mgonjwa":
            return prev_word in SWAHILI_POSSESSIVE_PREFIXES
    if category == "address":
        return prev_word in NON_PATIENT_ADDRESS_PREFIXES
    return False


def _scrub_labelled_pii_in_text(text: str, ctx: _ScrubContext) -> str:
    def _replace_category(
        category: str,
        *,
        skip_clinical_values: bool = False,
        require_digit_or_plus: bool = False,
        guard_compound_label: bool = False,
    ) -> Any:
        def _inner(match: re.Match[str]) -> str:
            if guard_compound_label and _is_compound_non_pii_label(match, category):
                return match.group(0)
            raw_value = match.group("value")
            cleaned = raw_value.strip(_OCR_TRAILING_NOISE_CHARS).strip()
            if not cleaned or _is_null_sentinel(cleaned) or PROTECTED_TOKEN_RE.search(cleaned):
                return match.group(0)
            if require_digit_or_plus and not _DIGIT_ONLY_RE.search(cleaned):
                return match.group(0)
            if skip_clinical_values and _looks_like_facility_or_clinical(cleaned):
                return match.group(0)
            token = ctx.record_redaction(category, cleaned)
            return f"{match.group('prefix')}{token}"

        return _inner

    text = _replace_outside_protected(text, EMAIL_LABEL_RE, _replace_category("email"))
    text = _replace_outside_protected(
        text,
        PHONE_LABEL_RE,
        _replace_category("phone", require_digit_or_plus=True),
    )
    text = _replace_outside_protected(text, ID_NUMBER_LABEL_RE, _replace_category("id_number"))
    text = _replace_outside_protected(
        text,
        ADDRESS_LABEL_RE,
        _replace_category("address", guard_compound_label=True),
    )
    text = _replace_outside_protected(
        text,
        STRICT_PERSON_LABEL_RE,
        _replace_category("person"),
    )
    text = _replace_outside_protected(
        text,
        ANCHORED_PERSON_LABEL_RE,
        _replace_category("person", skip_clinical_values=True, guard_compound_label=True),
    )
    return text


def _scrub_unlabelled_patterns_in_text(
    text: str,
    ctx: _ScrubContext,
    *,
    enable_name_heuristics: bool = True,
) -> str:
    def _replace_email(_match: re.Match[str]) -> str:
        ctx.redaction_counts["email"] += 1
        return REDACTED_EMAIL_TOKEN

    def _replace_phone(match: re.Match[str]) -> str:
        if not _is_valid_tz_phone_match(match.group(0)):
            return match.group(0)
        ctx.redaction_counts["phone"] += 1
        return REDACTED_PHONE_TOKEN

    def _replace_id(_match: re.Match[str]) -> str:
        ctx.redaction_counts["id_number"] += 1
        return REDACTED_ID_TOKEN

    def _replace_address(_match: re.Match[str]) -> str:
        ctx.redaction_counts["address"] += 1
        return REDACTED_ADDRESS_TOKEN

    text = _replace_outside_protected(text, UNLABELLED_EMAIL_RE, _replace_email)
    text = _replace_outside_protected(text, UNLABELLED_NIDA_RE, _replace_id)
    text = _replace_outside_protected(text, UNLABELLED_NHIF_RE, _replace_id)
    text = _replace_outside_protected(text, UNLABELLED_TZ_PHONE_RE, _replace_phone)
    text = _replace_outside_protected(text, UNLABELLED_PO_BOX_RE, _replace_address)
    text = _scrub_known_person_names(text, ctx)

    def _replace_titled_name(match: re.Match[str]) -> str:
        tokens = match.group(0).split()
        kept_name = [tokens[0]]
        trailing_clinical: list[str] = []
        for idx, token in enumerate(tokens[1:], start=1):
            if _is_allowlisted_word(token):
                trailing_clinical = tokens[idx:]
                break
            kept_name.append(token)
        if len(kept_name) < 2:
            return match.group(0)
        ctx.redaction_counts["person"] += 1
        suffix = f" {' '.join(trailing_clinical)}" if trailing_clinical else ""
        return f"{REDACTED_PERSON_TOKEN}{suffix}"

    text = _replace_outside_protected(text, TITLED_PERSON_RE, _replace_titled_name)

    if enable_name_heuristics:
        text = _scrub_unlabelled_title_case_names(text, ctx)

    return text


def _scrub_unlabelled_title_case_names(text: str, ctx: _ScrubContext) -> str:
    scrubbed_lines: list[str] = []
    for line in text.splitlines():
        segments = line.split("|")
        scrubbed_segments = [
            _scrub_title_case_runs_in_segment(segment, ctx) for segment in segments
        ]
        scrubbed_lines.append("|".join(scrubbed_segments))
    return "\n".join(scrubbed_lines)


def _is_label_position(segment: str, end_pos: int, matched_text: str) -> bool:
    remainder = segment[end_pos:].lstrip()
    if remainder.startswith((":", "=", "[")) or _LABEL_PUNCT_BEFORE_TOKEN_RE.match(remainder):
        return True
    return " ".join(matched_text.lower().split()) in NORMALIZED_BOUNDARY_LABELS


def _is_facility_boundary_at(words: list[str], index: int) -> bool:
    norm = _normalize_word(words[index])
    if norm in FACILITY_NOUN_TERMS:
        return True
    if norm not in FACILITY_MODIFIER_TERMS:
        return False
    for lookahead in words[index + 1 :]:
        next_norm = _normalize_word(lookahead)
        if next_norm in FACILITY_NOUN_TERMS:
            return True
        if next_norm not in FACILITY_MODIFIER_TERMS and not _is_allowlisted_word(lookahead):
            return False
    return False


def _has_full_name_word(words: list[str]) -> bool:
    return any(
        len(_normalize_word(word)) >= 2 and _normalize_word(word) not in NAME_PARTICLE_WORDS
        for word in words
    )


def _scrub_title_case_runs_in_segment(segment: str, ctx: _ScrubContext) -> str:
    protected = _protected_spans(segment)

    def _replace_run(match: re.Match[str]) -> str:
        if _overlaps_protected(match.start(), match.end(), protected):
            return match.group(0)
        if _is_label_position(segment, match.end(), match.group(0)):
            return match.group(0)

        words = match.group(0).split()
        rebuilt: list[str] = []
        current_name_words: list[str] = []

        def _flush_name_words(*, before_facility_noun: bool = False) -> None:
            if (
                not before_facility_noun
                and 2 <= len(current_name_words) <= 5
                and _has_full_name_word(current_name_words)
            ):
                ctx.redaction_counts["person"] += 1
                rebuilt.append(REDACTED_PERSON_TOKEN)
            else:
                rebuilt.extend(current_name_words)
            current_name_words.clear()

        for index, word in enumerate(words):
            if _is_allowlisted_word(word):
                _flush_name_words(before_facility_noun=_is_facility_boundary_at(words, index))
                rebuilt.append(word)
            else:
                current_name_words.append(word)
        _flush_name_words()
        return " ".join(rebuilt)

    after_title = TITLE_CASE_RUN_RE.sub(_replace_run, segment)

    protected_caps = _protected_spans(after_title)

    def _replace_all_caps(match: re.Match[str]) -> str:
        if _overlaps_protected(match.start(), match.end(), protected_caps):
            return match.group(0)
        if _is_label_position(after_title, match.end(), match.group(0)):
            return match.group(0)
        words = match.group(0).split()
        for word in words:
            norm = _normalize_word(word)
            if _is_allowlisted_word(word) or norm in ALL_CAPS_NON_NAME_WORDS:
                return match.group(0)
        ctx.redaction_counts["person"] += 1
        return REDACTED_PERSON_TOKEN

    return ALL_CAPS_RUN_RE.sub(_replace_all_caps, after_title)


def _scrub_free_text_segment(
    text: str,
    ctx: _ScrubContext,
    *,
    enable_name_heuristics: bool = True,
) -> str:
    if not text or not text.strip():
        return text
    # Strict order: hash lab numbers before redacting patient PII.
    result = _scrub_lab_numbers_in_text(text, ctx)
    result = _scrub_known_lab_ids(result, ctx)
    result = _scrub_labelled_pii_in_text(result, ctx)
    result = _scrub_unlabelled_patterns_in_text(
        result,
        ctx,
        enable_name_heuristics=enable_name_heuristics,
    )
    return result


def _scrub_structured_rows(rows: list[ParsedRow], ctx: _ScrubContext) -> list[ParsedRow]:
    resolved_per_row = [
        {header: _resolve_pii_canonical_field(header) for header in row.fields} for row in rows
    ]
    working_fields: list[dict[str, str]] = [{} for _ in rows]

    # Hash lab numbers across all rows before redacting PII so duplicate IDs link consistently.
    for row, resolved_headers, target in zip(rows, resolved_per_row, working_fields, strict=True):
        for header, value in row.fields.items():
            if resolved_headers[header] == "lab_number":
                cleaned = value.strip()
                if not cleaned or _is_null_sentinel(cleaned):
                    target[header] = value
                elif LAB_HASH_TOKEN_RE.fullmatch(cleaned):
                    target[header] = cleaned
                else:
                    target[header] = _hash_lab_value_or_list(cleaned, ctx)

    for row, resolved_headers, target in zip(rows, resolved_per_row, working_fields, strict=True):
        for header, value in row.fields.items():
            if header in target:
                continue
            canonical = resolved_headers[header]
            category = PII_CANONICAL_TO_CATEGORY.get(canonical or "")
            if category and category != "lab_number":
                cleaned = value.strip()
                if not cleaned or _is_null_sentinel(cleaned):
                    target[header] = value
                elif PROTECTED_TOKEN_RE.fullmatch(cleaned):
                    target[header] = cleaned
                else:
                    target[header] = ctx.record_redaction(category, cleaned)

    # Scrub unrecognized column headers once (handles headerless tables where row 0 holds PII).
    scrubbed_header_cache: dict[tuple[str, bool], str] = {}
    scrubbed_rows: list[ParsedRow] = []
    for row, resolved_headers, target in zip(rows, resolved_per_row, working_fields, strict=True):
        is_headerless_row = not any(resolved_headers.values())
        for header, value in row.fields.items():
            if header in target:
                continue
            if not value or not value.strip():
                target[header] = value
                continue
            canonical = resolved_headers[header]
            is_clinical_column = canonical in CLINICAL_CANONICAL_FIELDS
            target[header] = _scrub_free_text_segment(
                value,
                ctx,
                enable_name_heuristics=not is_clinical_column,
            )

        ordered_fields: dict[str, str] = {}
        scrubbed_canonical: dict[str, str] = {}
        for header in row.fields:
            canonical = resolved_headers[header]
            if canonical is not None:
                display_header = header
            else:
                cache_key = (header, is_headerless_row)
                if cache_key not in scrubbed_header_cache:
                    scrubbed_header_cache[cache_key] = _scrub_free_text_segment(
                        header,
                        ctx,
                        enable_name_heuristics=is_headerless_row,
                    )
                display_header = scrubbed_header_cache[cache_key]

            resolved_key = display_header
            suffix = 2
            while resolved_key in ordered_fields:
                resolved_key = f"{display_header} ({suffix})"
                suffix += 1
            value = target[header]
            ordered_fields[resolved_key] = value
            if canonical and value and canonical not in scrubbed_canonical:
                scrubbed_canonical[canonical] = value

        scrubbed_rows.append(
            ParsedRow(
                fields=ordered_fields,
                canonical_fields=scrubbed_canonical,
                source=row.source,
            )
        )

    return scrubbed_rows


def _format_docx_row(row: ParsedRow) -> str:
    return "\n".join(f"{key}: {value}" for key, value in row.fields.items() if value)


def _render_scrubbed_structured_document(
    document: ParsedDocument,
    scrubbed_paragraphs: list[str],
    scrubbed_rows: list[ParsedRow],
    ctx: _ScrubContext,
) -> str:
    if document.parser_used == "docx":
        blocks: list[str] = []
        row_cursor = 0
        total_rows = len(scrubbed_rows)

        while row_cursor < total_rows and scrubbed_rows[row_cursor].source is None:
            blocks.append(_format_docx_row(scrubbed_rows[row_cursor]))
            row_cursor += 1

        for para_index, (raw_paragraph, clean_paragraph) in enumerate(
            zip(document.paragraphs, scrubbed_paragraphs, strict=True)
        ):
            blocks.append(clean_paragraph)
            run_end = row_cursor
            while run_end < total_rows and scrubbed_rows[run_end].source == raw_paragraph:
                run_end += 1
            run_len = run_end - row_cursor
            if run_len > 0:
                later_same = sum(
                    1 for later in document.paragraphs[para_index + 1 :] if later == raw_paragraph
                )
                take = run_len if later_same == 0 else max(1, run_len // (later_same + 1))
                for _ in range(take):
                    blocks.append(_format_docx_row(scrubbed_rows[row_cursor]))
                    row_cursor += 1

        while row_cursor < total_rows:
            blocks.append(_format_docx_row(scrubbed_rows[row_cursor]))
            row_cursor += 1

        return "\n\n".join(block for block in blocks if block)

    if document.parser_used in ("xlsx", "xls"):
        sheet_order: list[str] = []
        rows_by_sheet: dict[str, list[ParsedRow]] = {}
        for row in scrubbed_rows:
            sheet_key = row.source or ""
            if sheet_key not in rows_by_sheet:
                sheet_order.append(sheet_key)
                rows_by_sheet[sheet_key] = []
            rows_by_sheet[sheet_key].append(row)

        include_sheet_headers = len(sheet_order) > 1
        blocks = []
        if scrubbed_paragraphs:
            blocks.append("\n".join(scrubbed_paragraphs))
        for sheet_name in sheet_order:
            lines: list[str] = []
            if include_sheet_headers and sheet_name:
                clean_sheet = _scrub_free_text_segment(
                    sheet_name,
                    ctx,
                    enable_name_heuristics=True,
                )
                lines.append(f"[Sheet: {clean_sheet}]")
            lines.extend(format_row_as_text(row) for row in rows_by_sheet[sheet_name])
            if lines:
                blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    lines = [*scrubbed_paragraphs, *(format_row_as_text(row) for row in scrubbed_rows)]
    return "\n".join(line for line in lines if line)


def _build_scrub_report(
    *,
    parser_used: str,
    ocr_used: bool,
    ocr_engine: str | None,
    page_count: int,
    row_count: int,
    char_count: int,
    redaction_counts: dict[str, int],
    lab_hashes_generated: int,
    duration_ms: int,
    error_code: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    normalized_counts = {
        category: int(redaction_counts.get(category, 0)) for category in PII_CATEGORY_ORDER
    }
    return {
        "schema_version": SCRUB_REPORT_SCHEMA_VERSION,
        "parser_used": parser_used,
        "ocr_used": bool(ocr_used),
        "ocr_engine": ocr_engine,
        "page_count": int(page_count),
        "row_count": int(row_count),
        "char_count": int(char_count),
        "redaction_counts": normalized_counts,
        "total_redactions": sum(normalized_counts.values()),
        "lab_hashes_generated": int(lab_hashes_generated),
        "duration_ms": max(0, int(duration_ms)),
        "completed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "error_code": error_code,
        "error_message": error_message,
    }


def _validate_raw_document_text_only(document: ParsedDocument) -> None:
    if not document.rows:
        assert_text_only_payload(document.text)
        return
    if document.text and document.text.strip():
        assert_text_only_payload(document.text)
    for paragraph in document.paragraphs:
        if paragraph and paragraph.strip():
            assert_text_only_payload(paragraph)
    for row in document.rows:
        if row.source and row.source.strip():
            assert_text_only_payload(row.source)
        for header, value in row.fields.items():
            if header and header.strip():
                assert_text_only_payload(header)
            if value and value.strip():
                assert_text_only_payload(value)


def scrub_text(
    raw_text: str,
    *,
    salt: str | None = None,
    parser_used: str = "pdf_text",
    ocr_used: bool = False,
    ocr_engine: str | None = None,
    page_count: int = 1,
    row_count: int = 0,
) -> ScrubResult:
    started = time.perf_counter()
    active_salt = resolve_pii_hash_salt(salt)
    # Enforce text-only guard before and after scrubbing so binary/media inputs cannot slip through.
    assert_text_only_payload(raw_text)

    ctx = _ScrubContext(active_salt)
    scrubbed_text = _scrub_free_text_segment(raw_text, ctx, enable_name_heuristics=True)
    validated_text = assert_text_only_payload(scrubbed_text)

    duration_ms = int(round((time.perf_counter() - started) * 1000))
    report = _build_scrub_report(
        parser_used=parser_used,
        ocr_used=ocr_used,
        ocr_engine=ocr_engine,
        page_count=page_count,
        row_count=row_count,
        char_count=len(validated_text),
        redaction_counts=ctx.redaction_counts,
        lab_hashes_generated=ctx.lab_hashes_generated,
        duration_ms=duration_ms,
    )
    return ScrubResult(
        scrubbed_text=validated_text,
        scrub_report=report,
        redaction_counts=dict(report["redaction_counts"]),
        lab_hashes_generated=report["lab_hashes_generated"],
        total_redactions=report["total_redactions"],
    )


def scrub_document(
    document: ParsedDocument,
    *,
    salt: str | None = None,
) -> ScrubResult:
    started = time.perf_counter()
    active_salt = resolve_pii_hash_salt(salt)
    _validate_raw_document_text_only(document)
    ctx = _ScrubContext(active_salt)

    if document.rows:
        scrubbed_rows = _scrub_structured_rows(document.rows, ctx)
        scrubbed_paragraphs = [
            _scrub_free_text_segment(paragraph, ctx, enable_name_heuristics=True)
            for paragraph in document.paragraphs
        ]
        if ctx.known_lab_hashes or ctx.known_person_names:
            for row in scrubbed_rows:
                updated_fields: dict[str, str] = {}
                for header, value in row.fields.items():
                    clean_header = (
                        header
                        if _resolve_pii_canonical_field(header) is not None
                        else _resweep_known_pii(header, ctx)
                    )
                    resolved_key = clean_header
                    suffix = 2
                    while resolved_key in updated_fields:
                        resolved_key = f"{clean_header} ({suffix})"
                        suffix += 1
                    updated_fields[resolved_key] = _resweep_known_pii(value, ctx)
                row.fields = updated_fields
            scrubbed_paragraphs = [
                _resweep_known_pii(paragraph, ctx) for paragraph in scrubbed_paragraphs
            ]
        scrubbed_text = _render_scrubbed_structured_document(
            document,
            scrubbed_paragraphs,
            scrubbed_rows,
            ctx,
        )
    else:
        scrubbed_text = _scrub_free_text_segment(
            document.text,
            ctx,
            enable_name_heuristics=True,
        )

    validated_text = assert_text_only_payload(scrubbed_text)
    duration_ms = int(round((time.perf_counter() - started) * 1000))
    report = _build_scrub_report(
        parser_used=document.parser_used,
        ocr_used=document.ocr_used,
        ocr_engine=document.ocr_engine,
        page_count=document.page_count,
        row_count=document.row_count or len(document.rows),
        char_count=len(validated_text),
        redaction_counts=ctx.redaction_counts,
        lab_hashes_generated=ctx.lab_hashes_generated,
        duration_ms=duration_ms,
    )
    return ScrubResult(
        scrubbed_text=validated_text,
        scrub_report=report,
        redaction_counts=dict(report["redaction_counts"]),
        lab_hashes_generated=report["lab_hashes_generated"],
        total_redactions=report["total_redactions"],
    )
