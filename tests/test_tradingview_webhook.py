from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete

from backend.core.config import get_settings
from backend.db.models import AnalysisHistory, MarketPrice
from backend.db.session import get_session_factory
from backend.main import app


def test_tradingview_webhook_auth_and_ingestion(monkeypatch):
    test_secret = "tv_test_secret_987654321"
    settings = get_settings()
    monkeypatch.setattr(settings, "webhook_secret", SecretStr(test_secret))

    with TestClient(app) as client:
        unauth_resp = client.post(
            "/api/v1/webhooks/tradingview",
            json={
                "secret": "wrong_secret",
                "symbol": "EUR/USD",
                "timeframe": "60",
                "price": "1.0850",
                "alert_name": "London Breakout",
            },
        )
        assert unauth_resp.status_code == 401

        bad_url_resp = client.post(
            "/api/v1/webhooks/tradingview",
            json={
                "secret": test_secret,
                "symbol": "EUR/USD",
                "timeframe": "60",
                "price": "1.0850",
                "chart_url": "https://malicious-site.example.com/chart",
            },
        )
        assert bad_url_resp.status_code == 422

        valid_resp = client.post(
            "/api/v1/webhooks/tradingview",
            json={
                "secret": test_secret,
                "symbol": "EUR/USD",
                "timeframe": "60",
                "price": "1.0854",
                "alert_name": "H1 Bullish BOS",
                "condition": "Close above 1.0850 swing high",
                "chart_url": "https://www.tradingview.com/chart/AbCdEfGh/",
            },
        )
        assert valid_resp.status_code == 202
        body = valid_resp.json()
        assert body["status"] == "accepted"
        assert body["analysis_only"] is True
        assert body["symbol"] == "EURUSD"
        assert body["timeframe"] == "H1"
        assert body["queued_for_ai_analysis"] is True
        history_id = body["history_id"]

    session_local = get_session_factory()
    with session_local() as db:
        db.execute(delete(AnalysisHistory).where(AnalysisHistory.id == history_id))
        db.execute(delete(MarketPrice).where(MarketPrice.source == "tradingview"))
        db.commit()