from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import EconomicEvent

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.fxstreet.com/economic-calendar",
}

VOLATILITY_MAP = {
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "NONE": "low",
    "3": "high",
    "2": "medium",
    "1": "low",
}


class CalendarSyncService:
    """Fetches weekly macroeconomic events from FXStreet Calendar API and bulk-upserts into economic_events."""

    def _fetch_fxstreet_events(self, now_utc: datetime) -> list[dict[str, Any]]:
        start_dt = (now_utc - timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z")
        end_dt = (now_utc + timedelta(days=6)).strftime("%Y-%m-%dT23:59:59Z")
        url = f"https://calendar-api.fxstreet.com/en/api/v1/eventDates/{start_dt}/{end_dt}"

        with httpx.Client(
            timeout=httpx.Timeout(8.0, connect=5.0),
            headers=BROWSER_HEADERS,
            follow_redirects=True,
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            raw_items = resp.json()

        if not isinstance(raw_items, list):
            return []

        normalized: list[dict[str, Any]] = []
        for item in raw_items:
            title = str(item.get("name") or item.get("title") or "").strip()
            currency = str(item.get("currencyCode") or item.get("currency") or "").strip().upper()
            date_raw = str(item.get("dateUtc") or item.get("date") or "").strip()
            vol_raw = str(item.get("volatility") or item.get("impact") or "LOW").strip().upper()
            actual = item.get("actual")
            consensus = item.get("consensus") if item.get("consensus") is not None else item.get("forecast")
            previous = item.get("previous")
            unit = str(item.get("unit") or "").strip()

            if not title or len(currency) != 3 or not date_raw:
                continue
            try:
                sched_dt = datetime.fromisoformat(date_raw.replace("Z", "+00:00")).astimezone(timezone.utc)
            except Exception:
                continue

            def _fmt(val: Any) -> str | None:
                if val is None or str(val).strip() == "":
                    return None
                s = f"{val}{unit}" if unit and not str(val).endswith(unit) else str(val)
                return s.strip()[:64]

            impact = VOLATILITY_MAP.get(vol_raw, "low")
            ext_id = hashlib.sha256(
                f"fxstreet:{currency}:{title}:{sched_dt.isoformat()}".encode("utf-8")
            ).hexdigest()[:64]

            normalized.append(
                {
                    "source": "fxstreet_calendar",
                    "external_event_id": ext_id,
                    "currency": currency[:8],
                    "title": title[:255],
                    "impact": impact[:16],
                    "scheduled_at_utc": sched_dt,
                    "actual_value": _fmt(actual),
                    "forecast_value": _fmt(consensus),
                    "previous_value": _fmt(previous),
                    "updated_at_utc": now_utc,
                }
            )
        return normalized

    def sync_weekly_calendar(self, db: Session) -> dict[str, Any]:
        now_utc = datetime.now(timezone.utc)
        parsed_rows = self._fetch_fxstreet_events(now_utc)
        if not parsed_rows:
            return {"inserted": 0, "updated": 0, "total_fetched": 0}

        keys = [r["external_event_id"] for r in parsed_rows]
        existing_map = {
            row.external_event_id: row
            for row in db.execute(
                select(EconomicEvent).where(EconomicEvent.external_event_id.in_(keys))
            ).scalars()
        }

        inserted = 0
        updated = 0
        seen: set[str] = set()
        for r in parsed_rows:
            eid = r["external_event_id"]
            if eid in seen:
                continue
            seen.add(eid)

            existing = existing_map.get(eid)
            if existing is None:
                db.add(EconomicEvent(**r))
                inserted += 1
            else:
                existing.impact = r["impact"]
                existing.actual_value = r["actual_value"] or existing.actual_value
                existing.forecast_value = r["forecast_value"] or existing.forecast_value
                existing.previous_value = r["previous_value"] or existing.previous_value
                existing.updated_at_utc = now_utc
                updated += 1

        db.commit()
        return {"inserted": inserted, "updated": updated, "total_fetched": len(parsed_rows)}