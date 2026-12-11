from fastapi.testclient import TestClient

from backend.main import app
from tests.test_technical_engine import _generate_trending_candles


def test_watchlist_scan_endpoint_ranks_and_enforces_70_pct_gate(monkeypatch):
    from backend.engines.sentiment_engine import SentimentAnalysisEngine

    orig_eval = SentimentAnalysisEngine.analyze_pair

    def mock_sentiment(self, db, symbol, *args, **kwargs):
        res = orig_eval(self, db, symbol, *args, **kwargs)
        # Make EURUSD strongly aligned across all 3 pillars; leave others neutral
        res["score"] = 45.0 if symbol == "EURUSD" else 0.0
        return res

    monkeypatch.setattr(
        "backend.engines.sentiment_engine.SentimentAnalysisEngine.analyze_pair",
        mock_sentiment,
    )

    candles = [
        {
            "open_time_utc": c["open_time_utc"].isoformat(),
            "open": str(c["open"]),
            "high": str(c["high"]),
            "low": str(c["low"]),
            "close": str(c["close"]),
            "tick_volume": c["tick_volume"],
        }
        for c in _generate_trending_candles(count=80, direction="up")
    ]

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/analysis/scan",
            json={
                "symbols": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"],
                "timeframe": "H1",
                "include_mtf": False,
                "policy_overrides": {"EUR": 90.0, "USD": -90.0, "GBP": 10.0, "JPY": 0.0, "XAU": 10.0},
                "supplied_candles_by_symbol": {
                    "EURUSD": candles,
                    "GBPUSD": candles,
                    "USDJPY": candles,
                    "XAUUSD": candles,
                },
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["analysis_only"] is True
        assert data["scanned_count"] == 4
        assert data["min_trade_confidence"] == 70.0
        assert len(data["results"]) == 4

        # EURUSD has 3-pillar alignment and must rank first with >70.0% confidence
        top = data["results"][0]
        assert top["symbol"] == "EURUSD"
        assert top["institutional_qualified"] is True
        assert top["confidence_score"] > 70.0
        assert top["decision"] in ("BUY BIAS", "STRONG BUY BIAS")

        # Any pair <= 70.0% must be blocked as NO TRADE
        for item in data["results"]:
            if item["confidence_score"] <= 70.0:
                assert item["institutional_qualified"] is False
                assert item["decision"] == "NO TRADE"
