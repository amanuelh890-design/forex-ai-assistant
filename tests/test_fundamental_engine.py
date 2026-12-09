from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from backend.db.models import EconomicEvent
from backend.db.session import get_session_factory
from backend.engines.fundamental_engine import FundamentalAnalysisEngine
from backend.services.calendar_service import EconomicCalendarService


def test_fundamental_engine_currency_differential_and_inverse_indicators():
    cal = EconomicCalendarService()
    fund = FundamentalAnalysisEngine()
    now_utc = datetime.now(timezone.utc)

    raw_events = [
        {
            "id": "fund_test_eur_cpi",
            "country": "EU",
            "event": "Eurozone CPI (YoY)",
            "impact": "high",
            "time": (now_utc - timedelta(hours=6)).isoformat(),
            "actual": "2.9%",
            "estimate": "2.4%",
            "prev": "2.4%",
        },
        {
            "id": "fund_test_usd_nfp",
            "country": "US",
            "event": "Nonfarm Payrolls",
            "impact": "high",
            "time": (now_utc - timedelta(hours=4)).isoformat(),
            "actual": "110K",
            "estimate": "195K",
            "prev": "210K",
        },
        {
            "id": "fund_test_usd_unemp",
            "country": "US",
            "event": "Unemployment Rate",
            "impact": "high",
            "time": (now_utc - timedelta(hours=4)).isoformat(),
            "actual": "4.4%",
            "estimate": "4.0%",
            "prev": "4.0%",
        },
        {
            "id": "fund_test_usd_fomc_upcoming",
            "country": "US",
            "event": "FOMC Interest Rate Decision",
            "impact": "high",
            "time": (now_utc + timedelta(hours=12)).isoformat(),
            "actual": None,
            "estimate": "4.50%",
            "prev": "4.50%",
        },
    ]

    normalized = cal.normalize_raw_events(raw_events, source_name="fund_unit_test")
    session_local = get_session_factory()

    with session_local() as db:
        try:
            cal.upsert_events_to_db(db, normalized)
            report = fund.analyze_pair(db, "EURUSD", reference_utc=now_utc)

            assert report["symbol"] == "EURUSD"
            assert report["base_currency"]["outlook"] in ("bullish", "strong_bullish")
            assert report["quote_currency"]["outlook"] in ("bearish", "strong_bearish")
            assert report["pair_bias"] in ("bullish", "strong_bullish")
            assert report["score"] > 20.0
            assert report["high_impact_upcoming_count"] == 1
            assert report["base_currency"]["verified_economic_data"]["released_events_count"] == 1
            assert report["quote_currency"]["verified_economic_data"]["released_events_count"] == 2
        finally:
            db.execute(delete(EconomicEvent).where(EconomicEvent.source == "fund_unit_test"))
            db.commit()