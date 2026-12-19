from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    service: str
    version: str
    health: str
    docs: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    redis: Literal["ok", "error"]
    llm_provider: str
    llm_model: str
    active_report_types: list[str]
