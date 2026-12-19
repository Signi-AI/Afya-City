from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.health import router as health_router
from app.core.config import get_settings
from app.schemas.health import RootResponse

settings = get_settings()

app = FastAPI(
    title="AfyaCity AI API",
    version=settings.app_version,
    description="Early-warning antimicrobial resistance surveillance API for Mbeya City.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api/v1")


@app.get("/", response_model=RootResponse, tags=["root"])
def read_root() -> RootResponse:
    return RootResponse(
        service="AfyaCity AI API",
        version=settings.app_version,
        health="/api/v1/health",
        docs="/docs",
    )
