import base64
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services.llm import (
    ALERT_SUMMARY_PROMPT_VERSION,
    EXTRACTION_PROMPT_VERSION,
    AlertSummaryInput,
    AlertSummaryResult,
    ExtractedLabRecord,
    ExtractionResult,
    LLMProvider,
    LLMProviderError,
    MockProvider,
    OpenAIProvider,
    TextOnlyPayloadError,
    assert_text_only_payload,
    get_llm_provider,
)


def _sample_alert_input(**overrides: object) -> AlertSummaryInput:
    payload: dict[str, object] = {
        "report_type": "amr_culture",
        "scope": "city",
        "organism_code": "eco",
        "organism_name": "Escherichia coli",
        "antibiotic_code": "CIP",
        "antibiotic_name": "Ciprofloxacin",
        "facility_names": [
            "Mbeya Zonal Referral Hospital",
            "Mbeya Regional Referral Hospital",
        ],
        "window_start": date(2026, 11, 16),
        "window_end": date(2026, 12, 13),
        "baseline_start": date(2026, 8, 24),
        "baseline_end": date(2026, 11, 15),
        "current_isolates_n": 25,
        "current_resistant_n": 18,
        "current_resistance_rate": 0.72,
        "current_ci_lower": 0.52,
        "current_ci_upper": 0.86,
        "baseline_isolates_n": 60,
        "baseline_resistant_n": 24,
        "baseline_resistance_rate": 0.40,
        "baseline_ci_lower": 0.29,
        "baseline_ci_upper": 0.53,
        "detector_name": "wilson_4w_vs_12w",
    }
    payload.update(overrides)
    return AlertSummaryInput(**payload)


def test_assert_text_only_payload_accepts_english_and_swahili_scrubbed_text() -> None:
    english_csv = (
        "facility,lab_no,specimen,organism,antibiotic,result,date\n"
        "Mbeya Zonal Referral Hospital,[REDACTED_LAB_NO],Blood,Klebsiella pneumoniae,"
        "Ceftriaxone,R,2026-12-10"
    )
    swahili_slip = (
        "Kituo: Hospitali ya Rufaa ya Mkoa Mbeya\n"
        "Jina la Mgonjwa: [REDACTED_PERSON]\n"
        "Namba ya Maabara: [REDACTED_LAB_NO]\n"
        "Sampuli: Mkojo | Bakteria: Escherichia coli | Dawa: Ciprofloxacin | Matokeo: R (72.5%)"
    )
    csv_with_colon_label = "column: data:image_id,2026-12-10\nUrine,E. coli,CIP,R"

    assert assert_text_only_payload(english_csv) == english_csv
    assert assert_text_only_payload(swahili_slip) == swahili_slip
    assert assert_text_only_payload(csv_with_colon_label) == csv_with_colon_label


@pytest.mark.parametrize(
    "bad_payload",
    [
        None,
        b"\x89PNG\r\n\x1a\nfake_png_bytes",
        b"plain utf8 bytes are still forbidden",
        bytearray(b"%PDF-1.7"),
        memoryview(b"raw bytes"),
        {"type": "image_url", "image_url": {"url": "https://example.local/slip.jpg"}},
        [{"type": "input_image", "image_url": "data:image/jpeg;base64,abc"}],
        12345,
        Path("en_scanned_slip.png"),
        "",
        "   \r\n\t  ",
        "scrubbed line\x00hidden binary",
        "%PDF-1.7\n1 0 obj",
        "   \x89PNG\r\n\x1a\nraw",
        "\xff\xd8\xff\xe0\x00\x10JFIF",
        "GIF89a\x01\x00\x01\x00",
        "GIF87a\x01\x00\x01\x00",
        "PK\x03\x04zipheader",
        "RIFF1234WEBPvp8 ",
        "Note: data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==",
        "DATA:IMAGE/JPEG;base64,/9j/4AAQSkZJRgABAQ==",
        "Inline svg data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>",
        "Embedded doc data:application/pdf;base64,JVBERi0xLjQ=",
        "Blob data:application/octet-stream;base64,AAAA",
        base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"A" * 16).decode("ascii"),
        base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"%PDF-1.7\n" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"GIF89a" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"GIF87a" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"\xff\xd8\xff\xe0" + b"A" * 24).decode("ascii"),
        '{"image_url": "https://example.local/slip.png"}',
        '{"input_image": "raw"}',
        '{"file_data": "JVBERi0"}',
        '{"input_file": "raw_doc"}',
        '{"input_audio": "raw_audio"}',
        "{'type': 'image_url', 'image_url': {'url': 'https://example.local/slip.png'}}",
        "data:image/svg+xml; charset=utf-8,<svg xmlns='http://www.w3.org/2000/svg'/>",
        "data:image/png; base64,AAAA",
        "data: image/jpeg;base64,/9j/4AAQSkZJRg==",
        "data%3Aimage%2Fsvg%2Bxml%2C%3Csvg%2F%3E",
        "data%3Aimage%2Fpng%3Bbase64%2CAAAA",
        "Facility: Mbeya\n%PDF-1.7\n1 0 obj",
        "Slip:\n\x89PNG\r\n\x1a\nraw",
        "Slip:\xff\xd8\xff\xe0\x00\x10JFIF",
        "Slip:PK\x03\x04zipdata",
        "Slip:RIFF1234WEBPvp8 ",
        "iVBORw0KGgoA\nAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC",
        base64.b64encode(b"\xff\xd8\xff\xfe\x00\x10" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"PK\x03\x04\x14\x00" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"II*\x00\x08\x00\x00\x00" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"MM\x00*\x00\x00\x00\x08" + b"A" * 24).decode("ascii"),
        base64.b64encode(b"RIFF\x12\x34\x56\x78WEBPVP8 " + b"A" * 24).decode("ascii"),
    ],
)
def test_assert_text_only_payload_rejects_binary_media_and_multimodal(bad_payload: object) -> None:
    with pytest.raises(TextOnlyPayloadError):
        assert_text_only_payload(bad_payload)
    assert issubclass(TextOnlyPayloadError, ValueError)


def test_extracted_lab_record_validation_boundaries() -> None:
    valid = ExtractedLabRecord(
        facility="Mbeya Hospital",
        specimen="Blood",
        organism="Klebsiella pneumoniae",
        antibiotic="Ceftriaxone",
        result="X",
        specimen_date="2026-12-10",
        age_group=None,
        sex=None,
        patient_setting="inpatient",
        field_confidences={"organism": 0.0, "antibiotic": 1.0, "result": 0.42},
        source_snippet="Blood | Klebsiella pneumoniae | Ceftriaxone | X",
    )
    assert valid.result == "X"

    with pytest.raises(ValidationError):
        ExtractedLabRecord(source_snippet="   ")

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            field_confidences={"organism": 1.01},
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            field_confidences={"organism": -0.01},
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            field_confidences={"organism": float("nan")},
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            patient_setting="emergency",  # type: ignore[arg-type]
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            source_snippet="snippet",
            patient_name="Juma Synthetic",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            field_confidences={"patient_name": 0.99},
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractedLabRecord(
            field_confidences={"organism": True},  # type: ignore[dict-item]
            source_snippet="snippet",
        )

    with pytest.raises(ValidationError):
        ExtractionResult(
            provider="   ",
            model="gpt-6",
            prompt_version=EXTRACTION_PROMPT_VERSION,
            input_sha256="a" * 64,
        )

    with pytest.raises(ValidationError):
        ExtractionResult(
            provider="mock",
            model="gpt-6",
            prompt_version=EXTRACTION_PROMPT_VERSION,
            input_sha256="z" * 64,
        )


def test_alert_summary_input_and_result_validation_boundaries() -> None:
    with pytest.raises(ValidationError):
        _sample_alert_input(current_isolates_n=10, current_resistant_n=11)

    with pytest.raises(ValidationError):
        _sample_alert_input(baseline_isolates_n=10, baseline_resistant_n=12)

    with pytest.raises(ValidationError):
        _sample_alert_input(current_ci_lower=0.80, current_ci_upper=0.50)

    with pytest.raises(ValidationError):
        _sample_alert_input(window_start=date(2026, 12, 20), window_end=date(2026, 12, 1))

    with pytest.raises(ValidationError):
        _sample_alert_input(organism_code="   ")

    with pytest.raises(ValidationError):
        _sample_alert_input(antibiotic_code="  ")

    with pytest.raises(ValidationError):
        _sample_alert_input(detector_name="   ")

    with pytest.raises(ValidationError):
        _sample_alert_input(organism_name="   ")

    with pytest.raises(ValidationError):
        _sample_alert_input(facility_names=["   "])

    with pytest.raises(ValidationError):
        AlertSummaryResult(
            summary_text="   ",
            provider="mock",
            model="gpt-6",
            prompt_version=ALERT_SUMMARY_PROMPT_VERSION,
            input_sha256="a" * 64,
        )

    with pytest.raises(ValidationError):
        AlertSummaryResult(
            summary_text="Valid summary",
            provider="mock",
            model="gpt-6",
            prompt_version=ALERT_SUMMARY_PROMPT_VERSION,
            input_sha256="not-hex" + "a" * 57,
        )


def test_factory_switches_providers_and_propagates_configured_model() -> None:
    mock_settings = Settings(llm_provider="mock", llm_model="gpt-6-pilot-mock")
    mock_provider = get_llm_provider(mock_settings)
    assert isinstance(mock_provider, MockProvider)
    assert isinstance(mock_provider, LLMProvider)
    assert mock_provider.provider_name == "mock"
    assert mock_provider.model_name == "gpt-6-pilot-mock"

    openai_settings = Settings(
        llm_provider=" OpenAI ",
        llm_model="gpt-6-custom-release",
        openai_api_key="sk-test-synthetic-key",
        openai_base_url="https://api.example.test/v1/",
        llm_timeout_seconds=30.0,
    )
    openai_provider = get_llm_provider(openai_settings)
    assert isinstance(openai_provider, OpenAIProvider)
    assert openai_provider.provider_name == "openai"
    assert openai_provider.model_name == "gpt-6-custom-release"

    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        get_llm_provider(Settings(llm_provider="openai", llm_model="gpt-6", openai_api_key=""))

    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        get_llm_provider(Settings(llm_provider="anthropic", llm_model="claude-4"))

    with pytest.raises(ValueError, match="LLM_MODEL"):
        get_llm_provider(Settings(llm_provider="mock", llm_model="   "))


def test_factory_reads_default_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LLM_MODEL", "gpt-6-from-env")
    get_settings.cache_clear()
    try:
        provider = get_llm_provider()
        assert isinstance(provider, MockProvider)
        assert provider.model_name == "gpt-6-from-env"
    finally:
        get_settings.cache_clear()


def test_mock_provider_extraction_is_deterministic_and_preserves_provenance() -> None:
    provider = get_llm_provider(Settings(llm_provider="mock", llm_model="gpt-6-ci"))
    scrubbed_text = (
        "Mbeya Zonal Referral Hospital | [REDACTED_LAB_NO] | Urine | E. coli | Ciprofloxacin | R\n"
        "Second scrubbed line"
    )

    first = provider.extract_lab_records(scrubbed_text, report_type="amr_culture")
    second = provider.extract_lab_records(scrubbed_text, report_type="amr_culture")

    assert isinstance(first, ExtractionResult)
    assert first == second
    assert first.provider == "mock"
    assert first.model == "gpt-6-ci"
    assert first.prompt_version == EXTRACTION_PROMPT_VERSION
    assert first.report_type == "amr_culture"
    assert len(first.input_sha256) == 64
    assert len(first.records) == 1
    record = first.records[0]
    assert record.source_snippet == (
        "Mbeya Zonal Referral Hospital | [REDACTED_LAB_NO] | Urine | E. coli | Ciprofloxacin | R"
    )
    assert all(0.0 <= score <= 1.0 for score in record.field_confidences.values())


def test_mock_provider_alert_summary_and_report_type_gating() -> None:
    provider = get_llm_provider(Settings(llm_provider="mock", llm_model="gpt-6-ci"))
    summary_input = _sample_alert_input()

    first = provider.draft_alert_summary(summary_input)
    second = provider.draft_alert_summary(summary_input)

    assert first == second
    assert first.provider == "mock"
    assert first.model == "gpt-6-ci"
    assert first.prompt_version == ALERT_SUMMARY_PROMPT_VERSION
    assert "Escherichia coli" in first.summary_text
    assert "Ciprofloxacin" in first.summary_text
    assert "72.0%" in first.summary_text
    assert "CMOH" in first.summary_text
    assert len(first.key_points) >= 2
    assert len(first.limitations) >= 1

    with pytest.raises(ValueError, match="unsupported or disabled"):
        provider.extract_lab_records("Urine | E. coli | Ciprofloxacin | R", "cholera_outbreak")

    with pytest.raises(ValueError, match="unsupported or disabled"):
        provider.draft_alert_summary(_sample_alert_input(report_type="cholera_outbreak"))

    with pytest.raises(TextOnlyPayloadError):
        provider.extract_lab_records(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]

    with pytest.raises(TextOnlyPayloadError):
        provider.draft_alert_summary(
            _sample_alert_input(facility_names=["data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="])
        )

    with pytest.raises(ValueError, match="Report type"):
        provider.extract_lab_records("Urine | E. coli | CIP | R", None)  # type: ignore[arg-type]

    with pytest.raises(TextOnlyPayloadError):
        provider.draft_alert_summary(b"\x89PNG\r\n\x1a\n")  # type: ignore[arg-type]


def test_openai_provider_propagates_model_and_enforces_text_only_request() -> None:
    captured_requests: list[tuple[httpx.Request, dict[str, object]]] = []
    structured_response = {
        "records": [
            {
                "facility": "Mbeya Regional Referral Hospital",
                "specimen": "Blood",
                "organism": "Klebsiella pneumoniae",
                "antibiotic": "Ceftriaxone",
                "result": "R",
                "specimen_date": "2026-12-11",
                "age_group": "15-49",
                "sex": "M",
                "patient_setting": "inpatient",
                "field_confidences": {
                    "facility": 0.95,
                    "specimen": 0.98,
                    "organism": 0.99,
                    "antibiotic": 0.97,
                    "result": 0.99,
                    "specimen_date": 0.93,
                },
                "source_snippet": "Blood | Klebsiella pneumoniae | Ceftriaxone | R | 2026-12-11",
            }
        ],
        "warnings": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((request, body))
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(structured_response),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 112, "completion_tokens": 84},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAIProvider(
        api_key="sk-test-synthetic-secret",
        model="gpt-6-next-snapshot",
        base_url="https://api.openai.test/v1",
        http_client=client,
    )

    scrubbed_text = "Blood | Klebsiella pneumoniae | Ceftriaxone | R | 2026-12-11"
    result = provider.extract_lab_records(scrubbed_text, report_type="amr_culture")

    assert len(captured_requests) == 1
    request, sent_body = captured_requests[0]
    assert str(request.url) == "https://api.openai.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test-synthetic-secret"
    assert sent_body["model"] == "gpt-6-next-snapshot"

    messages = sent_body["messages"]
    assert isinstance(messages, list) and len(messages) == 2
    for message in messages:
        assert isinstance(message["content"], str)
    raw_sent = json.dumps(sent_body)
    for forbidden_key in ("image_url", "input_image", "file_data", "data:image"):
        assert forbidden_key not in raw_sent

    assert result.provider == "openai"
    assert result.model == "gpt-6-next-snapshot"
    assert result.prompt_version == EXTRACTION_PROMPT_VERSION
    assert result.input_tokens == 112
    assert result.output_tokens == 84
    assert result.latency_ms is not None and result.latency_ms >= 0
    assert len(result.records) == 1
    assert result.records[0].organism == "Klebsiella pneumoniae"
    assert result.records[0].field_confidences["organism"] == 0.99


def test_openai_provider_draft_alert_summary_matches_canonical_hash() -> None:
    captured_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_models.append(body["model"])
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "summary_text": (
                                        "Rising ciprofloxacin resistance in E. coli observed "
                                        "across two Mbeya facilities; pending CMOH review."
                                    ),
                                    "key_points": ["Current rate 72.0% vs 40.0% baseline."],
                                    "limitations": ["Surveillance draft only; not prescribing."],
                                }
                            ),
                        }
                    }
                ],
                "usage": {"input_tokens": 90, "output_tokens": 45},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    openai_provider = OpenAIProvider(
        api_key="sk-test-synthetic-secret",
        model="gpt-6-summary-model",
        http_client=client,
    )
    mock_provider = MockProvider(model="gpt-6-summary-model")
    summary_input = _sample_alert_input()

    openai_result = openai_provider.draft_alert_summary(summary_input)
    mock_result = mock_provider.draft_alert_summary(summary_input)

    assert captured_models == ["gpt-6-summary-model"]
    assert openai_result.provider == "openai"
    assert openai_result.model == "gpt-6-summary-model"
    assert openai_result.input_sha256 == mock_result.input_sha256
    assert openai_result.input_tokens == 90
    assert openai_result.output_tokens == 45


def test_openai_provider_blocks_image_and_disabled_report_type_before_network() -> None:
    request_count = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(status_code=200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAIProvider(
        api_key="sk-test-synthetic-secret",
        model="gpt-6-guard",
        http_client=client,
    )

    with pytest.raises(TextOnlyPayloadError):
        provider.extract_lab_records(b"\xff\xd8\xff\xe0jpeg_bytes")  # type: ignore[arg-type]

    with pytest.raises(TextOnlyPayloadError):
        provider.extract_lab_records("slip data:image/jpeg;base64,/9j/4AAQSkZJRg==")

    with pytest.raises(ValueError, match="unsupported or disabled"):
        provider.extract_lab_records("valid scrubbed text", report_type="cholera_outbreak")

    with pytest.raises(TextOnlyPayloadError):
        provider.draft_alert_summary(
            {"type": "image_url", "image_url": "https://example.local/x.png"}  # type: ignore[arg-type]
        )

    assert request_count == 0


def test_openai_provider_error_paths_never_leak_api_key() -> None:
    secret_key = "sk-do-not-leak-this-secret"

    def error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=429, json={"error": {"message": "rate limited"}})

    provider_429 = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(error_handler)),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider_429.extract_lab_records("Urine | E. coli | CIP | R")
    assert exc_info.value.error_code == "http_429"
    assert secret_key not in str(exc_info.value)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider_timeout = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(LLMProviderError) as timeout_exc:
        provider_timeout.extract_lab_records("Urine | E. coli | CIP | R")
    assert timeout_exc.value.error_code == "timeout"

    def bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=200, text="<html>bad gateway</html>")

    provider_bad_json = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(bad_json_handler)),
    )
    with pytest.raises(LLMProviderError) as bad_json_exc:
        provider_bad_json.extract_lab_records("Urine | E. coli | CIP | R")
    assert bad_json_exc.value.error_code == "invalid_json"

    def extra_pii_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "records": [
                                        {
                                            "organism": "E. coli",
                                            "patient_name": "Should Fail",
                                            "source_snippet": "E. coli",
                                        }
                                    ]
                                }
                            ),
                        }
                    }
                ]
            },
        )

    provider_extra_pii = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(extra_pii_handler)),
    )
    with pytest.raises(LLMProviderError) as schema_exc:
        provider_extra_pii.extract_lab_records("Urine | E. coli | CIP | R")
    assert schema_exc.value.error_code == "schema_validation_error"

    def blank_summary_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"summary_text": "   "}),
                        }
                    }
                ]
            },
        )

    provider_blank_summary = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(blank_summary_handler)),
    )
    with pytest.raises(LLMProviderError) as blank_exc:
        provider_blank_summary.draft_alert_summary(_sample_alert_input())
    assert blank_exc.value.error_code == "schema_validation_error"

    def empty_choices_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=200, json={"choices": []})

    provider_empty_choices = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(empty_choices_handler)),
    )
    with pytest.raises(LLMProviderError) as empty_choices_exc:
        provider_empty_choices.extract_lab_records("Urine | E. coli | CIP | R")
    assert empty_choices_exc.value.error_code == "empty_choices"

    def empty_content_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={"choices": [{"message": {"role": "assistant", "content": None}}]},
        )

    provider_empty_content = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(empty_content_handler)),
    )
    with pytest.raises(LLMProviderError) as empty_content_exc:
        provider_empty_content.extract_lab_records("Urine | E. coli | CIP | R")
    assert empty_content_exc.value.error_code == "empty_content"

    def bool_usage_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"records": [], "warnings": []}),
                        }
                    }
                ],
                "usage": {"prompt_tokens": True, "completion_tokens": False},
            },
        )

    provider_bool_usage = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(bool_usage_handler)),
    )
    bool_usage_result = provider_bool_usage.extract_lab_records("Urine | E. coli | CIP | R")
    assert bool_usage_result.input_tokens is None
    assert bool_usage_result.output_tokens is None

    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        OpenAIProvider(api_key=secret_key, model="gpt-6", base_url="ftp://invalid.host")

    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        OpenAIProvider(api_key=secret_key, model="gpt-6", base_url="https://   /v1")

    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        OpenAIProvider(api_key=secret_key, model="gpt-6", base_url="https://")

    for bad_timeout in (0, -5, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="llm_timeout_seconds"):
            OpenAIProvider(
                api_key=secret_key,
                model="gpt-6",
                timeout_seconds=bad_timeout,  # type: ignore[arg-type]
            )

    def redirect_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=302, headers={"location": "https://redirect.test"})

    provider_redirect = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(redirect_handler)),
    )
    with pytest.raises(LLMProviderError) as redirect_exc:
        provider_redirect.extract_lab_records("Urine | E. coli | CIP | R")
    assert redirect_exc.value.error_code == "http_302"

    def refusal_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "refusal": "Unable to comply with request.",
                        }
                    }
                ]
            },
        )

    provider_refusal = OpenAIProvider(
        api_key=secret_key,
        model="gpt-6",
        http_client=httpx.Client(transport=httpx.MockTransport(refusal_handler)),
    )
    with pytest.raises(LLMProviderError) as refusal_exc:
        provider_refusal.extract_lab_records("Urine | E. coli | CIP | R")
    assert refusal_exc.value.error_code == "model_refusal"


def test_openai_provider_creates_managed_httpx_client_when_none_injected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {"exited": False}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        return httpx.Response(
            status_code=200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"records": [], "warnings": []}),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    created_clients: list[httpx.Client] = []
    real_client_cls = httpx.Client

    class SpyClient(real_client_cls):
        def __init__(self, *, timeout: float) -> None:
            observed["timeout"] = timeout
            super().__init__(transport=httpx.MockTransport(handler), timeout=timeout)
            created_clients.append(self)

        def __exit__(self, *args: object) -> None:
            observed["exited"] = True
            super().__exit__(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(httpx, "Client", SpyClient)
    provider = OpenAIProvider(
        api_key="sk-test-synthetic-secret",
        model="gpt-6-default-client",
        base_url="https://api.openai.test/v1",
        timeout_seconds=15.5,
    )

    result = provider.extract_lab_records("Urine | E. coli | CIP | R")

    assert result.model == "gpt-6-default-client"
    assert observed["timeout"] == 15.5
    assert observed["url"] == "https://api.openai.test/v1/chat/completions"
    assert observed["exited"] is True
    assert len(created_clients) == 1
    assert created_clients[0].is_closed is True


def test_llm_service_modules_do_not_hardcode_model_names() -> None:
    llm_dir = Path(__file__).resolve().parents[1] / "app" / "services" / "llm"
    for py_file in llm_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert "gpt-" not in content.lower(), f"Hardcoded model found in {py_file.name}"
