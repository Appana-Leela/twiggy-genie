"""Liveness and readiness health-check endpoints."""

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.database import check_database_connection

router = APIRouter(prefix="/api", tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    phase: str


class ReadinessResponse(BaseModel):
    status: str
    database: str
    detail: str | None = None
    pricing_defaults: dict[str, int | float]


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
def health_check() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        phase=f"release-{settings.app_version}",
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
    summary="Readiness probe (PostgreSQL connectivity)",
)
def readiness_check(response: Response) -> ReadinessResponse:
    settings = get_settings()
    db_status, detail = check_database_connection()
    is_ready = db_status == "connected"
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if is_ready else "not_ready",
        database=db_status,
        detail=detail,
        pricing_defaults={
            "delivery_fee_inr": settings.delivery_fee_inr,
            "platform_fee_inr": settings.platform_fee_inr,
            "tax_rate_percent": settings.tax_rate_percent,
            "high_value_threshold_inr": settings.high_value_threshold_inr,
        },
    )
