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
    compute_text_sha256,
    serialize_alert_summary_input,
    validate_active_report_type,
    validate_alert_summary_input_text,
)
from app.services.llm.guard import assert_text_only_payload

MAX_SNIPPET_LENGTH = 240


def _first_non_empty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:MAX_SNIPPET_LENGTH]
    return text.strip()[:MAX_SNIPPET_LENGTH]


def _estimate_token_count(text: str) -> int:
    return max(1, len(text.split()))


class MockProvider(LLMProvider):
    provider_name = "mock"

    def extract_lab_records(
        self,
        scrubbed_text: str,
        report_type: str = "amr_culture",
    ) -> ExtractionResult:
        validated_text = assert_text_only_payload(scrubbed_text)
        active_report_type = validate_active_report_type(report_type)
        snippet = _first_non_empty_line(validated_text)

        record = ExtractedLabRecord(
            facility="Mbeya Zonal Referral Hospital",
            specimen="Urine",
            organism="Escherichia coli",
            antibiotic="Ciprofloxacin",
            result="R",
            specimen_date="2026-12-14",
            age_group="15-49",
            sex="F",
            patient_setting="outpatient",
            field_confidences={
                "facility": 0.96,
                "specimen": 0.95,
                "organism": 0.98,
                "antibiotic": 0.97,
                "result": 0.99,
                "specimen_date": 0.94,
                "age_group": 0.90,
                "sex": 0.92,
                "patient_setting": 0.88,
            },
            source_snippet=snippet,
        )

        return ExtractionResult(
            report_type=active_report_type,
            records=[record],
            provider=self.provider_name,
            model=self.model_name,
            prompt_version=EXTRACTION_PROMPT_VERSION,
            input_sha256=compute_text_sha256(validated_text),
            input_tokens=_estimate_token_count(validated_text),
            output_tokens=64,
            latency_ms=0,
            warnings=[],
        )

    def draft_alert_summary(self, summary_input: AlertSummaryInput) -> AlertSummaryResult:
        validated_input = validate_alert_summary_input_text(summary_input)
        validate_active_report_type(validated_input.report_type)
        serialized_input = serialize_alert_summary_input(validated_input)

        organism_label = summary_input.organism_name or summary_input.organism_code
        antibiotic_label = summary_input.antibiotic_name or summary_input.antibiotic_code
        facilities_label = (
            ", ".join(summary_input.facility_names)
            if summary_input.facility_names
            else "reporting facilities"
        )
        current_pct = summary_input.current_resistance_rate * 100.0
        baseline_pct = summary_input.baseline_resistance_rate * 100.0
        current_ci_low_pct = summary_input.current_ci_lower * 100.0
        current_ci_high_pct = summary_input.current_ci_upper * 100.0

        summary_text = (
            f"Surveillance signal ({summary_input.scope} scope): {organism_label} resistance to "
            f"{antibiotic_label} increased to {current_pct:.1f}% "
            f"({summary_input.current_resistant_n}/{summary_input.current_isolates_n} isolates, "
            f"95% CI {current_ci_low_pct:.1f}%-{current_ci_high_pct:.1f}%) during "
            f"{summary_input.window_start.isoformat()} to {summary_input.window_end.isoformat()}, "
            f"compared with a baseline of {baseline_pct:.1f}% "
            f"({summary_input.baseline_resistant_n}/{summary_input.baseline_isolates_n} isolates) "
            f"across {facilities_label}. This statistical draft requires CMOH verification and "
            "does not constitute individual clinical diagnosis or treatment guidance."
        )

        key_points = [
            (
                f"Current window ({summary_input.window_start.isoformat()} to "
                f"{summary_input.window_end.isoformat()}): {current_pct:.1f}% resistant "
                f"(n={summary_input.current_isolates_n})."
            ),
            (
                f"Baseline window ({summary_input.baseline_start.isoformat()} to "
                f"{summary_input.baseline_end.isoformat()}): {baseline_pct:.1f}% resistant "
                f"(n={summary_input.baseline_isolates_n})."
            ),
            f"Affected scope: {summary_input.scope} ({facilities_label}).",
        ]
        limitations = [
            f"Detected via {summary_input.detector_name}; confirm lab workflow and denominators.",
            "Draft surveillance summary pending CMOH review before clinician dispatch.",
        ]

        return AlertSummaryResult(
            summary_text=summary_text,
            key_points=key_points,
            limitations=limitations,
            provider=self.provider_name,
            model=self.model_name,
            prompt_version=ALERT_SUMMARY_PROMPT_VERSION,
            input_sha256=compute_text_sha256(serialized_input),
            input_tokens=_estimate_token_count(serialized_input),
            output_tokens=_estimate_token_count(summary_text),
            latency_ms=0,
        )
