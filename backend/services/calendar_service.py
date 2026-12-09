import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging
from backend.db.models import EconomicEvent
from backend.services.normalizer import split_currency_pair

logger = setup_logging()

_IMPACT_MAP: dict[str, str] = {
    "high": "high",
    "3": "high",
    "red": "high",
    "medium": "medium",
    "moderate": "medium",
    "2": "medium",
    "orange": "medium",
    "low": "low",
    "1": "low",
    "yellow": "low",
}

_COUNTRY_TO_CURRENCY: dict[str, str] = {
    "US": "USD",
    "USD": "USD",
    "EU": "EUR",
    "EUR": "EUR",
    "DE": "EUR",
    "FR": "EUR",
    "GB": "GBP",
    "UK": "GBP",
    "GBP": "GBP",
    "JP": "JPY",
    "JPY": "JPY",
    "CH": "CHF",
    "CHF": "CHF",
    "CA": "CAD",
    "CAD": "CAD",
    "AU": "AUD",
    "AUD": "AUD",
    "NZ": "NZD",
    "NZD": "NZD",
}


def normalize_impact(raw_impact: Any) -> str:
    key = str(raw_impact or "low").strip().lower()
    return _IMPACT_MAP.get(key, "low")


def normalize_event_currency(raw_code: Any) -> str:
    code = str(raw_code or "").strip().upper()
    return _COUNTRY_TO_CURRENCY.get(code, code[:3] if len(code) >= 3 else "USD")


def parse_utc_timestamp(raw_time: Any) -> datetime:
    if isinstance(raw_time, datetime):
        return raw_time.astimezone(timezone.utc) if raw_time.tzinfo else raw_time.replace(tzinfo=timezone.utc)
    text = str(raw_time).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=timezone.utc)


class EconomicCalendarService:
    """Authorized economic calendar ingestion and event-risk query service."""

    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self.settings = get_settings()
        self.timeout_seconds = timeout_seconds

    def is_configured(self) -> bool:
        key = self.settings.economic_calendar_api_key.get_secret_value().strip()
        return bool(key)

    def normalize_raw_events(
        self,
        raw_items: list[dict[str, Any]],
        source_name: str | None = None,
    ) -> list[dict[str, Any]]:
        """Normalize heterogeneous provider event objects into canonical EconomicEvent dicts."""
        provider = source_name or self.settings.economic_calendar_provider
        normalized: list[dict[str, Any]] = []

        for item in raw_items:
            title = str(item.get("event") or item.get("title") or "").strip()
            raw_time = item.get("time") or item.get("date") or item.get("scheduled_at_utc")
            if not title or not raw_time:
                continue

            currency = normalize_event_currency(
                item.get("currency") or item.get("country")
            )
            impact = normalize_impact(item.get("impact"))
            scheduled_utc = parse_utc_timestamp(raw_time)

            ext_id = str(item.get("id") or "").strip()
            if not ext_id:
                digest_seed = f"{provider}:{currency}:{title}:{scheduled_utc.isoformat()}"
                ext_id = hashlib.sha256(digest_seed.encode("utf-8")).hexdigest()[:32]

            def _fmt_val(val: Any) -> str | None:
                if val is None or str(val).strip() == "":
                    return None
                return str(val).strip()

            normalized.append(
                {
                    "source": provider,
                    "external_event_id": ext_id,
                    "currency": currency,
                    "title": title[:255],
                    "impact": impact,
                    "scheduled_at_utc": scheduled_utc,
                    "actual_value": _fmt_val(item.get("actual")),
                    "forecast_value": _fmt_val(item.get("estimate") or item.get("forecast")),
                    "previous_value": _fmt_val(item.get("prev") or item.get("previous")),
                }
            )

        return normalized

    def fetch_upcoming_events_from_api(self, days_ahead: int = 7) -> dict[str, Any]:
        """Fetch economic calendar events from the configured authorized API provider."""
        if not self.is_configured():
            return {
                "status": "unconfigured",
                "provider": self.settings.economic_calendar_provider,
                "detail": "ECONOMIC_CALENDAR_API_KEY is not configured in .env.",
                "events": [],
            }

        now_utc = datetime.now(timezone.utc)
        start_date = (now_utc - timedelta(days=1)).strftime("%Y-%m-%d")
        end_date = (now_utc + timedelta(days=max(1, min(days_ahead, 30)))).strftime("%Y-%m-%d")
        api_key = self.settings.economic_calendar_api_key.get_secret_value().strip()

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.get(
                    self.settings.economic_calendar_api_url,
                    params={
                        "from": start_date,
                        "to": end_date,
                        "token": api_key,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()

            raw_list = (
                payload.get("economicCalendar", [])
                if isinstance(payload, dict)
                else payload
            )
            if not isinstance(raw_list, list):
                raw_list = []

            events = self.normalize_raw_events(raw_list)
            return {
                "status": "ok",
                "provider": self.settings.economic_calendar_provider,
                "fetched_at_utc": now_utc,
                "count": len(events),
                "events": events,
            }
        except Exception as exc:
            logger.error("Economic calendar fetch failed: %s", exc.__class__.__name__)
            return {
                "status": "error",
                "provider": self.settings.economic_calendar_provider,
                "error_type": exc.__class__.__name__,
                "events": [],
            }

    def upsert_events_to_db(self, db: Session, events: list[dict[str, Any]]) -> int:
        """Idempotently upsert normalized economic events into Neon PostgreSQL."""
        if not events:
            return 0

        stmt = pg_insert(EconomicEvent).values(events)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_economic_event_source_ext_id",
            set_={
                "impact": stmt.excluded.impact,
                "scheduled_at_utc": stmt.excluded.scheduled_at_utc,
                "actual_value": stmt.excluded.actual_value,
                "forecast_value": stmt.excluded.forecast_value,
                "previous_value": stmt.excluded.previous_value,
            },
        )
        db.execute(stmt)
        db.commit()
        return len(events)

    def get_pair_event_risks(
        self,
        db: Session,
        symbol: str,
        lookahead_hours: int = 24,
        reference_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """Query upcoming high/medium-impact events affecting either currency of a pair."""
        base_ccy, quote_ccy = split_currency_pair(symbol)
        now_utc = reference_utc or datetime.now(timezone.utc)
        horizon_utc = now_utc + timedelta(hours=max(1, lookahead_hours))

        stmt = (
            select(EconomicEvent)
            .where(
                EconomicEvent.currency.in_([base_ccy, quote_ccy]),
                EconomicEvent.scheduled_at_utc >= now_utc,
                EconomicEvent.scheduled_at_utc <= horizon_utc,
            )
            .order_by(EconomicEvent.scheduled_at_utc.asc())
        )
        rows = db.execute(stmt).scalars().all()

        events_out = [
            {
                "currency": row.currency,
                "title": row.title,
                "impact": row.impact,
                "scheduled_at_utc": row.scheduled_at_utc.isoformat(),
                "forecast": row.forecast_value,
                "previous": row.previous_value,
                "actual": row.actual_value,
            }
            for row in rows
        ]
        high_impact_count = sum(1 for e in events_out if e["impact"] == "high")

        return {
            "symbol": f"{base_ccy}{quote_ccy}",
            "currencies": [base_ccy, quote_ccy],
            "lookahead_hours": lookahead_hours,
            "high_impact_count": high_impact_count,
            "elevated_event_risk": high_impact_count > 0,
            "upcoming_events": events_out,
        }