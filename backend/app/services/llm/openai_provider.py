import math
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.schemas.llm import (
    AlertSummaryInput,
    AlertSummaryResult,
    ExtractedLabRecord,
    ExtractionResult,
)
from app.services.llm.base import (
    ALERT_SUMMARY_PROMPT_VERSION,
    EXTRACTION_PROMPT_VERSION,
    LLMProvider,
    LLMProviderError,
    compute_text_sha256,
    serialize_alert_summary_input,
    validate_active_report_type,
    validate_alert_summary_input_text,
)
from app.services.llm.guard import assert_text_only_payload

EXTRACTION_SYSTEM_PROMPT = (
    "You extract structured antimicrobial resistance (AMR) lab records from de-identified text. "
    "Extract only: facility, specimen, organism, antibiotic, result (S/I/R or raw text if "
    "invalid), specimen_date, age_group, sex, patient_setting (inpatient or outpatient), "
    "field_confidences (0.0 to 1.0 per extracted field), and the exact de-identified "
    "source_snippet. Never guess or fabricate missing or uncertain values; return null and low "
    "confidence instead. Never output patient names, phone numbers, or clinical treatment advice."
)

ALERT_SUMMARY_SYSTEM_PROMPT = (
    "You draft concise public-health AMR surveillance alert summaries for the City Medical "
    "Officer of Health (CMOH) strictly from the provided statistical data. Summarize the "
    "organism-antibiotic resistance shift, isolate counts, confidence intervals, and affected "
    "facilities. Never diagnose individual patients, prescribe treatment, or claim causation "
    "beyond the provided surveillance statistics."
)


class _OpenAIExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: list[ExtractedLabRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class _OpenAIAlertSummaryPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary_text: str = Field(min_length=1)
    key_points: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("summary_text")
    @classmethod
    def validate_summary_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("summary_text must not be blank.")
        return value


def _assert_text_only_messages(messages: list[dict[str, str]]) -> None:
    for message in messages:
        if message.get("role") not in {"system", "user"}:
            raise ValueError("Only system and user text messages are permitted.")
        assert_text_only_payload(message.get("content"))


def _extract_usage_tokens(body: dict[str, Any]) -> tuple[int | None, int | None]:
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return None, None
    raw_in = usage.get("prompt_tokens", usage.get("input_tokens"))
    raw_out = usage.get("completion_tokens", usage.get("output_tokens"))
    input_tokens = (
        raw_in if isinstance(raw_in, int) and not isinstance(raw_in, bool) and raw_in >= 0 else None
    )
    output_tokens = (
        raw_out
        if isinstance(raw_out, int) and not isinstance(raw_out, bool) and raw_out >= 0
        else None
    )
    return input_tokens, output_tokens


class OpenAIProvider(LLMProvider):
    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        super().__init__(model=model)
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("OPENAI_API_KEY must be configured when LLM_PROVIDER=openai.")
        if not isinstance(base_url, str):
            raise ValueError("OPENAI_BASE_URL must be an http:// or https:// URL.")
        normalized_base_url = base_url.strip().rstrip("/")
        parsed_url = urlparse(normalized_base_url)
        if (
            parsed_url.scheme not in {"http", "https"}
            or not parsed_url.netloc
            or any(ch.isspace() for ch in parsed_url.netloc)
        ):
            raise ValueError("OPENAI_BASE_URL must be a valid http:// or https:// URL.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("llm_timeout_seconds must be a positive finite number.")

        self._api_key = api_key.strip()
        self._base_url = normalized_base_url
        self._timeout_seconds = float(timeout_seconds)
        self._http_client = http_client

    def _post_structured_chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any],
    ) -> tuple[str, int | None, int | None, int]:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        # Defense-in-depth: re-verify text-only boundary right before outbound HTTP dispatch.
        _assert_text_only_messages(messages)

        request_body = {
            "model": self._model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": json_schema,
                },
            },
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        endpoint = f"{self._base_url}/chat/completions"

        started_at = time.perf_counter()
        try:
            if self._http_client is not None:
                response = self._http_client.post(endpoint, headers=headers, json=request_body)
            else:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    response = client.post(endpoint, headers=headers, json=request_body)
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                "OpenAI API request timed out.",
                error_code="timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                "OpenAI API HTTP transport failed.",
                error_code="http_error",
            ) from exc
        latency_ms = max(0, int((time.perf_counter() - started_at) * 1000))

        if not (200 <= response.status_code < 300):
            raise LLMProviderError(
                f"OpenAI API returned HTTP {response.status_code}.",
                error_code=f"http_{response.status_code}",
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise LLMProviderError(
                "OpenAI API returned non-JSON response.",
                error_code="invalid_json",
            ) from exc

        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMProviderError(
                "OpenAI API response did not include any choices.",
                error_code="empty_choices",
            )
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        refusal = message.get("refusal") if isinstance(message, dict) else None
        if isinstance(refusal, str) and refusal.strip():
            raise LLMProviderError(
                "OpenAI model refused to generate the requested structured output.",
                error_code="model_refusal",
            )
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMProviderError(
                "OpenAI API response message content was missing or non-text.",
                error_code="empty_content",
            )

        input_tokens, output_tokens = _extract_usage_tokens(body)
        return content, input_tokens, output_tokens, latency_ms

    def extract_lab_records(
        self,
        scrubbed_text: str,
        report_type: str = "amr_culture",
    ) -> ExtractionResult:
        validated_text = assert_text_only_payload(scrubbed_text)
        active_report_type = validate_active_report_type(report_type)
        user_prompt = (
            f"Report type: {active_report_type}\n"
            "Extract all AMR culture records from the following de-identified lab text:\n\n"
            f"{validated_text}"
        )

        content, input_tokens, output_tokens, latency_ms = self._post_structured_chat(
            system_prompt=EXTRACTION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_name="amr_extraction_result",
            json_schema=_OpenAIExtractionPayload.model_json_schema(),
        )

        try:
            parsed = _OpenAIExtractionPayload.model_validate_json(content)
        except ValidationError as exc:
            raise LLMProviderError(
                "OpenAI extraction response failed schema validation.",
                error_code="schema_validation_error",
            ) from exc

        return ExtractionResult(
            report_type=active_report_type,
            records=parsed.records,
            provider=self.provider_name,
            model=self.model_name,
            prompt_version=EXTRACTION_PROMPT_VERSION,
            input_sha256=compute_text_sha256(validated_text),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            warnings=parsed.warnings,
        )

    def draft_alert_summary(self, summary_input: AlertSummaryInput) -> AlertSummaryResult:
        validated_input = validate_alert_summary_input_text(summary_input)
        validate_active_report_type(validated_input.report_type)
        serialized_input = serialize_alert_summary_input(validated_input)
        user_prompt = (
            "Draft a public-health AMR alert summary for CMOH review using strictly this JSON:\n"
            f"{serialized_input}"
        )

        content, input_tokens, output_tokens, latency_ms = self._post_structured_chat(
            system_prompt=ALERT_SUMMARY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_name="amr_alert_summary",
            json_schema=_OpenAIAlertSummaryPayload.model_json_schema(),
        )

        try:
            parsed = _OpenAIAlertSummaryPayload.model_validate_json(content)
        except ValidationError as exc:
            raise LLMProviderError(
                "OpenAI alert summary response failed schema validation.",
                error_code="schema_validation_error",
            ) from exc

        return AlertSummaryResult(
            summary_text=parsed.summary_text,
            key_points=parsed.key_points,
            limitations=parsed.limitations,
            provider=self.provider_name,
            model=self.model_name,
            prompt_version=ALERT_SUMMARY_PROMPT_VERSION,
            input_sha256=compute_text_sha256(serialized_input),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
        )
