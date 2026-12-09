import hmac
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging
from backend.db.models import AnalysisHistory, ForexSymbol, MarketPrice
from backend.db.session import get_db
from backend.services.normalizer import (
    infer_pip_size,
    normalize_symbol,
    normalize_timeframe,
    split_currency_pair,
)

logger = setup_logging()
router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])


class TradingViewAlertPayload(BaseModel):
    """Validated schema for incoming TradingView JSON alert messages."""

    secret: str | None = Field(default=None, max_length=256)
    symbol: str = Field(..., min_length=6, max_length=32)
    timeframe: str = Field(..., min_length=1, max_length=16)
    price: Decimal | None = Field(default=None, gt=0)
    bid: Decimal | None = Field(default=None, gt=0)
    ask: Decimal | None = Field(default=None, gt=0)
    alert_name: str = Field(default="TradingView Alert", min_length=1, max_length=120)
    condition: str = Field(default="", max_length=500)
    chart_url: str | None = Field(default=None, max_length=512)
    timestamp_utc: datetime | None = Field(default=None)

    @field_validator("chart_url")
    @classmethod
    def validate_tradingview_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not (
            host == "tradingview.com" or host.endswith(".tradingview.com")
        ):
            raise ValueError("chart_url must be an HTTPS link on tradingview.com")
        return value.strip()


class TradingViewWebhookResponse(BaseModel):
    status: str
    analysis_only: bool
    symbol: str
    timeframe: str
    alert_name: str
    history_id: int
    queued_for_ai_analysis: bool
    received_at_utc: str


def _verify_webhook_secret(header_secret: str | None, body_secret: str | None) -> None:
    """Verify shared webhook secret using constant-time comparison."""
    configured = get_settings().webhook_secret.get_secret_value().strip()
    if not configured or configured == "change_me_to_a_strong_random_secret":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook authentication secret is not configured on the server.",
        )

    candidate = (header_secret or body_secret or "").strip()
    if not candidate or not hmac.compare_digest(candidate, configured):
        logger.warning("Rejected unauthorized TradingView webhook attempt.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook authentication credentials.",
        )


@router.post(
    "/tradingview",
    response_model=TradingViewWebhookResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def receive_tradingview_alert(
    payload: TradingViewAlertPayload,
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
    db: Session = Depends(get_db),
) -> TradingViewWebhookResponse:
    """
    Receive and validate a TradingView alert webhook, normalize symbol/timeframe,
    store quote/audit records in Neon PostgreSQL, and queue for AI analysis.
    """
    _verify_webhook_secret(x_webhook_secret, payload.secret)

    try:
        canonical_symbol = normalize_symbol(payload.symbol)
        canonical_tf = normalize_timeframe(payload.timeframe)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    now_utc = datetime.now(timezone.utc)
    event_time = payload.timestamp_utc or now_utc
    if event_time.tzinfo is None:
        event_time = event_time.replace(tzinfo=timezone.utc)

    base_ccy, quote_ccy = split_currency_pair(canonical_symbol)
    sym_row = db.execute(
        select(ForexSymbol).where(ForexSymbol.symbol == canonical_symbol)
    ).scalar_one_or_none()

    if sym_row is None:
        sym_row = ForexSymbol(
            symbol=canonical_symbol,
            base_currency=base_ccy,
            quote_currency=quote_ccy,
            pip_size=infer_pip_size(canonical_symbol),
            digits=3 if quote_ccy == "JPY" else 5,
        )
        db.add(sym_row)
        db.flush()

    bid_val = payload.bid or payload.price
    ask_val = payload.ask or payload.price
    if bid_val is not None and ask_val is not None:
        db.add(
            MarketPrice(
                symbol_id=sym_row.id,
                source="tradingview",
                bid=bid_val,
                ask=ask_val,
                spread_points=None,
                quoted_at_utc=event_time,
            )
        )

    report_snapshot: dict[str, Any] = {
        "pipeline_stage": "queued_for_ai_analysis",
        "alert_name": payload.alert_name,
        "timeframe": canonical_tf,
        "condition": payload.condition,
        "trigger_price": str(payload.price) if payload.price is not None else None,
        "chart_url": payload.chart_url,
        "note": "Historical OHLC candles must be fetched from MT5; TradingView webhooks supply alert metadata only.",
    }
    freshness_snapshot: dict[str, Any] = {
        "source": "tradingview_webhook",
        "event_timestamp_utc": event_time.isoformat(),
        "received_at_utc": now_utc.isoformat(),
    }

    history_entry = AnalysisHistory(
        symbol_id=sym_row.id,
        signal_id=None,
        trigger_source="tradingview_webhook",
        model_used=get_settings().gemini_model,
        full_report_json=report_snapshot,
        data_freshness_json=freshness_snapshot,
    )
    db.add(history_entry)
    db.commit()
    db.refresh(history_entry)

    logger.info(
        "Accepted TradingView alert '%s' for %s (%s) [history_id=%d]",
        payload.alert_name,
        canonical_symbol,
        canonical_tf,
        history_entry.id,
    )

    return TradingViewWebhookResponse(
        status="accepted",
        analysis_only=True,
        symbol=canonical_symbol,
        timeframe=canonical_tf,
        alert_name=payload.alert_name,
        history_id=history_entry.id,
        queued_for_ai_analysis=True,
        received_at_utc=now_utc.isoformat(),
    )