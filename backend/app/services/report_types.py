from dataclasses import dataclass


@dataclass(frozen=True)
class ReportTypeConfig:
    """Metadata and activation state for a surveillance report type."""

    key: str
    display_name: str
    enabled: bool


class ReportTypeRegistry:
    """Registry controlling which surveillance report types are active."""

    def __init__(self) -> None:
        self._types: dict[str, ReportTypeConfig] = {
            "amr_culture": ReportTypeConfig(
                key="amr_culture",
                display_name="Antimicrobial Resistance Culture",
                enabled=True,
            ),
            "cholera_outbreak": ReportTypeConfig(
                key="cholera_outbreak",
                display_name="Cholera Outbreak Surveillance",
                enabled=False,
            ),
        }

    def get(self, key: str) -> ReportTypeConfig | None:
        return self._types.get(key)

    def get_active_report_types(self) -> list[str]:
        return [cfg.key for cfg in self._types.values() if cfg.enabled]


report_type_registry = ReportTypeRegistry()
