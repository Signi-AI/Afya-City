import redis
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.db import check_database_health
from app.schemas.health import HealthResponse
from app.services.report_types import report_type_registry

router = APIRouter(tags=["health"])


def check_redis_health(redis_url: str) -> bool:
    """Verify Redis connectivity with a PING command."""
    try:
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        return bool(client.ping())
    except Exception:
        return False


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "Service degraded"}},
)
def get_health() -> HealthResponse | JSONResponse:
    """Return service, database, Redis, LLM config, and active report type status."""
    settings = get_settings()
    db_ok = check_database_health()
    redis_ok = check_redis_health(settings.redis_url)
    overall = "ok" if (db_ok and redis_ok) else "degraded"

    payload = HealthResponse(
        status=overall,
        version=settings.app_version,
        database="ok" if db_ok else "error",
        redis="ok" if redis_ok else "error",
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        active_report_types=report_type_registry.get_active_report_types(),
    )
    if overall != "ok":
        return JSONResponse(status_code=503, content=payload.model_dump())
    return payload
