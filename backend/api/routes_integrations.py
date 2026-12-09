import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from backend.core.config import get_settings
from backend.db.session import check_database_health
from backend.services.calendar_service import EconomicCalendarService
from backend.services.gemini_client import check_gemini_health
from backend.services.mt5_service import MT5ReadOnlyService
from backend.services.myfxbook_service import MyfxbookService

router = APIRouter(prefix="/api/v1/integrations", tags=["Integrations"])


class IntegrationStatusResponse(BaseModel):
    timestamp_utc: str
    analysis_only: bool
    integrations: dict[str, Any]


@router.get("/status", response_model=IntegrationStatusResponse)
async def get_integrations_status() -> IntegrationStatusResponse:
    """Return real-time connection and configuration status for all data integrations."""
    settings = get_settings()
    mt5_svc = MT5ReadOnlyService()
    myfx_svc = MyfxbookService()
    cal_svc = EconomicCalendarService()

    db_health, gemini_health, mt5_health = await asyncio.gather(
        asyncio.to_thread(check_database_health),
        asyncio.to_thread(check_gemini_health),
        asyncio.to_thread(mt5_svc.get_status),
    )

    webhook_secret = settings.webhook_secret.get_secret_value().strip()
    webhook_configured = bool(
        webhook_secret and webhook_secret != "change_me_to_a_strong_random_secret"
    )

    return IntegrationStatusResponse(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        analysis_only=True,
        integrations={
            "neon_postgresql": db_health,
            "gemini_ai": gemini_health,
            "metatrader_5": mt5_health,
            "tradingview_webhook": {
                "status": "ready" if webhook_configured else "unconfigured",
                "endpoint": "/api/v1/webhooks/tradingview",
            },
            "myfxbook": {
                "status": "configured" if myfx_svc.is_configured() else "unconfigured",
                "base_url": settings.myfxbook_base_url,
            },
            "economic_calendar": {
                "status": "configured" if cal_svc.is_configured() else "unconfigured",
                "provider": settings.economic_calendar_provider,
            },
        },
    )