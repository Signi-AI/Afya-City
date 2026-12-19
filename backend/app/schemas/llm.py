import math
import re
from datetime import date
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
EXTRACTED_FIELD_NAMES = frozenset(
    {
        "facility",
        "specimen",
        "organism",
        "antibiotic",
        "result",
        "specimen_date",
        "age_group",
        "sex",
        "patient_setting",
    }
)


def _require_non_blank(value: str, field_name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be blank.")
    return stripped


def _require_sha256_hex(value: str) -> str:
    if not SHA256_HEX_RE.fullmatch(value):
        raise ValueError("input_sha256 must be a 64-character lowercase hexadecimal digest.")
    return value


class ExtractedLabRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facility: str | None = None
    specimen: str | None = None
    organism: str | None = None
    antibiotic: str | None = None
    result: str | None = None
    specimen_date: str | None = None
    age_group: str | None = None
    sex: str | None = None
    patient_setting: Literal["inpatient", "outpatient"] | None = None
    field_confidences: dict[str, float] = Field(default_factory=dict)
    source_snippet: str = Field(min_length=1)

    @field_validator("source_snippet")
    @classmethod
    def validate_source_snippet(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_snippet must not be blank.")
        return value

    @field_validator("field_confidences", mode="before")
    @classmethod
    def reject_boolean_confidences(cls, value: object) -> object:
        if isinstance(value, dict):
            for field_name, score in value.items():
                if isinstance(score, bool):
                    raise ValueError(
                        f"Confidence score for '{field_name}' must be a float, not a boolean."
                    )
        return value

    @field_validator("field_confidences")
    @classmethod
    def validate_field_confidences(cls, value: dict[str, float]) -> dict[str, float]:
        for field_name, score in value.items():
            if field_name not in EXTRACTED_FIELD_NAMES:
                raise ValueError(
                    f"Unknown field_confidences key '{field_name}'. "
                    f"Allowed keys: {sorted(EXTRACTED_FIELD_NAMES)}."
                )
            if not math.isfinite(score) or score < 0.0 or score > 1.0:
                raise ValueError(
                    f"Confidence score for '{field_name}' must be between 0.0 and 1.0."
                )
        return value


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str = "amr_culture"
    records: list[ExtractedLabRecord] = Field(default_factory=list)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    input_sha256: str = Field(min_length=64, max_length=64)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)
    warnings: list[str] = Field(default_factory=list)

    @field_validator("report_type", "provider", "model", "prompt_version")
    @classmethod
    def validate_non_blank_metadata(cls, value: str, info: ValidationInfo) -> str:
        return _require_non_blank(value, info.field_name or "field")

    @field_validator("input_sha256")
    @classmethod
    def validate_input_sha256(cls, value: str) -> str:
        return _require_sha256_hex(value)


class AlertSummaryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str = "amr_culture"
    scope: Literal["facility", "city"]
    organism_code: str = Field(min_length=1)
    organism_name: str | None = None
    antibiotic_code: str = Field(min_length=1)
    antibiotic_name: str | None = None
    facility_names: list[str] = Field(default_factory=list)
    window_start: date
    window_end: date
    baseline_start: date
    baseline_end: date
    current_isolates_n: int = Field(ge=0)
    current_resistant_n: int = Field(ge=0)
    current_resistance_rate: float = Field(ge=0.0, le=1.0)
    current_ci_lower: float = Field(ge=0.0, le=1.0)
    current_ci_upper: float = Field(ge=0.0, le=1.0)
    baseline_isolates_n: int = Field(ge=0)
    baseline_resistant_n: int = Field(ge=0)
    baseline_resistance_rate: float = Field(ge=0.0, le=1.0)
    baseline_ci_lower: float = Field(ge=0.0, le=1.0)
    baseline_ci_upper: float = Field(ge=0.0, le=1.0)
    detector_name: str = Field(default="wilson_4w_vs_12w", min_length=1)

    @field_validator("report_type", "organism_code", "antibiotic_code", "detector_name")
    @classmethod
    def validate_required_identifiers(cls, value: str, info: ValidationInfo) -> str:
        return _require_non_blank(value, info.field_name or "field")

    @field_validator("organism_name", "antibiotic_name")
    @classmethod
    def validate_optional_labels(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        return _require_non_blank(value, info.field_name or "field")

    @field_validator("facility_names")
    @classmethod
    def validate_facility_names(cls, values: list[str]) -> list[str]:
        return [_require_non_blank(name, "facility_names") for name in values]

    @model_validator(mode="after")
    def validate_statistical_bounds(self) -> "AlertSummaryInput":
        float_fields = (
            self.current_resistance_rate,
            self.current_ci_lower,
            self.current_ci_upper,
            self.baseline_resistance_rate,
            self.baseline_ci_lower,
            self.baseline_ci_upper,
        )
        if not all(math.isfinite(val) for val in float_fields):
            raise ValueError("Rate and confidence interval values must be finite numbers.")
        if self.current_resistant_n > self.current_isolates_n:
            raise ValueError("current_resistant_n cannot exceed current_isolates_n.")
        if self.baseline_resistant_n > self.baseline_isolates_n:
            raise ValueError("baseline_resistant_n cannot exceed baseline_isolates_n.")
        if self.current_ci_lower > self.current_ci_upper:
            raise ValueError("current_ci_lower cannot exceed current_ci_upper.")
        if self.baseline_ci_lower > self.baseline_ci_upper:
            raise ValueError("baseline_ci_lower cannot exceed baseline_ci_upper.")
        if self.window_start > self.window_end:
            raise ValueError("window_start cannot be after window_end.")
        if self.baseline_start > self.baseline_end:
            raise ValueError("baseline_start cannot be after baseline_end.")
        return self


class AlertSummaryResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary_text: str = Field(min_length=1)
    key_points: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    input_sha256: str = Field(min_length=64, max_length=64)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    latency_ms: int | None = Field(default=None, ge=0)

    @field_validator("summary_text")
    @classmethod
    def validate_summary_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("summary_text must not be blank.")
        return value

    @field_validator("provider", "model", "prompt_version")
    @classmethod
    def validate_non_blank_metadata(cls, value: str, info: ValidationInfo) -> str:
        return _require_non_blank(value, info.field_name or "field")

    @field_validator("input_sha256")
    @classmethod
    def validate_input_sha256(cls, value: str) -> str:
        return _require_sha256_hex(value)
