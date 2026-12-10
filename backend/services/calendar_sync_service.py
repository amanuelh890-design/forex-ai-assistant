import hashlib
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import EconomicEvent

PUBLIC_FX_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


class CalendarSyncService:
    """Fetches the current week's macroeconomic schedule and upserts events into Neon PostgreSQL."""

    def sync_weekly_calendar(self, db: Session, url: str = PUBLIC_FX_CALENDAR_URL) -> dict[str, Any]:
        inserted = 0
        updated = 0

        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            events = resp.json()

        if not isinstance(events, list):
            return {"inserted": 0, "updated": 0, "total_fetched": 0}

        for item in events:
            title = str(item.get("title") or "").strip()
            currency = str(item.get("country") or "").strip().upper()
            date_raw = str(item.get("date") or "").strip()
            impact_raw = str(item.get("impact") or "low").strip().lower()
            forecast = str(item.get("forecast") or "").strip() or None
            previous = str(item.get("previous") or "").strip() or None

            if not title or len(currency) != 3 or not date_raw:
                continue

            try:
                sched_dt = datetime.fromisoformat(date_raw).astimezone(timezone.utc)
            except Exception:
                continue

            impact = impact_raw if impact_raw in {"high", "medium", "low"} else "low"
            ext_id = hashlib.sha256(
                f"{currency}:{title}:{sched_dt.isoformat()}".encode("utf-8")
            ).hexdigest()[:48]

            existing = db.execute(
                select(EconomicEvent).where(EconomicEvent.external_id == ext_id)
            ).scalar_one_or_none()

            if existing is None:
                db.add(
                    EconomicEvent(
                        external_id=ext_id,
                        currency=currency,
                        title=title[:300],
                        impact=impact,
                        scheduled_at_utc=sched_dt,
                        forecast=forecast,
                        previous=previous,
                        source="faireconomy_feed",
                    )
                )
                inserted += 1
            else:
                existing.impact = impact
                existing.forecast = forecast or existing.forecast
                existing.previous = previous or existing.previous
                updated += 1

        db.commit()
        return {"inserted": inserted, "updated": updated, "total_fetched": len(events)}