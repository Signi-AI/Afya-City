import hashlib
import json
from abc import ABC, abstractmethod

from app.schemas.llm import AlertSummaryInput, AlertSummaryResult, ExtractionResult
from app.services.llm.guard import TextOnlyPayloadError, assert_text_only_payload
from app.services.report_types import report_type_registry

EXTRACTION_PROMPT_VERSION = "amr_extract_v1"
ALERT_SUMMARY_PROMPT_VERSION = "amr_alert_summary_v1"


class LLMProviderError(RuntimeError):
    def __init__(self, message: str, *, error_code: str = "provider_error") -> None:
        super().__init__(message)
        self.error_code = error_code


def compute_text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def serialize_alert_summary_input(summary_input: AlertSummaryInput) -> str:
    return json.dumps(summary_input.model_dump(mode="json"), sort_keys=True)


def validate_active_report_type(report_type: object) -> str:
    if not isinstance(report_type, str):
        raise ValueError("Report type must be a non-empty string.")
    normalized = report_type.strip()
    config = report_type_registry.get(normalized)
    if config is None or not config.enabled:
        raise ValueError(f"Report type '{report_type}' is unsupported or disabled.")
    return normalized


def validate_alert_summary_input_text(summary_input: object) -> AlertSummaryInput:
    if not isinstance(summary_input, AlertSummaryInput):
        raise TextOnlyPayloadError(
            "Alert summary input must be an AlertSummaryInput instance; "
            "raw binary or unstructured payloads are forbidden."
        )
    text_fields = [
        summary_input.organism_code,
        summary_input.antibiotic_code,
        summary_input.detector_name,
    ]
    if summary_input.organism_name is not None:
        text_fields.append(summary_input.organism_name)
    if summary_input.antibiotic_name is not None:
        text_fields.append(summary_input.antibiotic_name)
    text_fields.extend(summary_input.facility_names)
    for field_value in text_fields:
        assert_text_only_payload(field_value)
    return summary_input


class LLMProvider(ABC):
    provider_name: str

    def __init__(self, *, model: str) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("LLM model identifier must be non-empty.")
        self._model = model.strip()

    @property
    def model_name(self) -> str:
        return self._model

    @abstractmethod
    def extract_lab_records(
        self,
        scrubbed_text: str,
        report_type: str = "amr_culture",
    ) -> ExtractionResult:
        raise NotImplementedError

    @abstractmethod
    def draft_alert_summary(self, summary_input: AlertSummaryInput) -> AlertSummaryResult:
        raise NotImplementedError
