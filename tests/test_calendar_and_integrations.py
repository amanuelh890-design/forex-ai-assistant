from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.db.models import EconomicEvent
from backend.db.session import get_session_factory
from backend.main import app
from backend.services.calendar_service import EconomicCalendarService


def test_economic_calendar_normalization_upsert_and_risk_query():
    cal = EconomicCalendarService()
    base_time = datetime.now(timezone.utc) + timedelta(hours=3)

    raw_batch_1 = [
        {
            "id": "test_us_cpi_2026_12",
            "country": "US",
            "event": "Consumer Price Index (YoY)",
            "impact": "high",
            "time": base_time.isoformat(),
            "estimate": "2.6%",
            "prev": "2.7%",
            "actual": None,
        },
        {
            "id": "test_jp_retail_2026_12",
            "country": "JP",
            "event": "Retail Sales (YoY)",
            "impact": "low",
            "time": base_time.isoformat(),
            "estimate": "1.8%",
            "prev": "1.5%",
            "actual": None,
        },
    ]

    normalized_1 = cal.normalize_raw_events(raw_batch_1, source_name="test_provider")
    assert len(normalized_1) == 2
    assert normalized_1[0]["currency"] == "USD"
    assert normalized_1[0]["impact"] == "high"

    session_local = get_session_factory()
    with session_local() as db:
        try:
            inserted = cal.upsert_events_to_db(db, normalized_1)
            assert inserted == 2

            raw_batch_1[0]["actual"] = "2.5%"
            normalized_2 = cal.normalize_raw_events(raw_batch_1, source_name="test_provider")
            cal.upsert_events_to_db(db, normalized_2)

            risk = cal.get_pair_event_risks(db, "EURUSD", lookahead_hours=12)
            assert risk["symbol"] == "EURUSD"
            assert risk["elevated_event_risk"] is True
            assert risk["high_impact_count"] == 1
            assert risk["upcoming_events"][0]["actual"] == "2.5%"
        finally:
            db.execute(delete(EconomicEvent).where(EconomicEvent.source == "test_provider"))
            db.commit()


def test_integrations_status_endpoint():
    with TestClient(app) as client:
        resp = client.get("/api/v1/integrations/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["analysis_only"] is True
        assert body["integrations"]["neon_postgresql"]["status"] == "connected"
        assert body["integrations"]["tradingview_webhook"]["status"] == "ready"