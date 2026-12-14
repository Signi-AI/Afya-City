from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Typed health status response for the AfyaCity AI API."""

    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    redis: Literal["ok", "error"]
    llm_provider: str
    llm_model: str
    active_report_types: list[str]
