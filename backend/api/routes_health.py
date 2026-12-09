import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from backend.core.config import get_settings
from backend.db.session import check_database_health
from backend.services.gemini_client import check_gemini_health

router = APIRouter(tags=["System Health"])


class LivenessResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    analysis_only: bool
    auto_trading_enabled: bool
    timestamp_utc: str


class ReadinessResponse(BaseModel):
    status: str
    timestamp_utc: str
    analysis_only: bool
    database: dict[str, Any]
    gemini: dict[str, Any]


@router.get("/healthz", response_model=LivenessResponse)
async def liveness_check() -> LivenessResponse:
    """Fast process liveness probe."""
    settings = get_settings()
    return LivenessResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.app_env,
        analysis_only=True,
        auto_trading_enabled=settings.enable_auto_trading,
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/readyz", response_model=ReadinessResponse)
async def readiness_check() -> ReadinessResponse:
    """Deep readiness check verifying Neon PostgreSQL and Gemini API connectivity."""
    db_health, gemini_health = await asyncio.gather(
        asyncio.to_thread(check_database_health),
        asyncio.to_thread(check_gemini_health),
    )

    overall_ready = (
        db_health.get("status") == "connected"
        and gemini_health.get("status") == "connected"
    )

    return ReadinessResponse(
        status="ready" if overall_ready else "degraded",
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        analysis_only=True,
        database=db_health,
        gemini=gemini_health,
    )