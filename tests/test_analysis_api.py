from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.db.models import (
    AnalysisHistory,
    FundamentalAnalysis,
    SentimentAnalysis,
    TechnicalAnalysis,
    TradingSignal,
)
from backend.db.session import get_session_factory
from backend.main import app
from backend.services.ai_intelligence import StructuredTradingReport
from tests.test_technical_engine import _generate_trending_candles


def test_full_analysis_run_and_chat_endpoints(monkeypatch):
    def fake_generate_with_retry(self, contents, config):
        if getattr(config, "response_schema", None) is StructuredTradingReport:
            return SimpleNamespace(
                parsed=StructuredTradingReport(
                    symbol="EURUSD",
                    timeframe="H1",
                    decision="BUY BIAS",
                    executive_summary="EURUSD displays aligned bullish technical momentum.",
                    fundamental_explanation="Macro differential favors EUR over USD.",
                    technical_explanation="H1 structure prints higher highs above EMA20 and EMA50.",
                    sentiment_explanation="Sentiment baseline neutral with no adverse crowding.",
                    conflicting_signals=[],
                    upcoming_risk_warnings=[],
                    trade_plan_rationale="Entry zone anchored to H1 structure with R:R >= 1.8.",
                    data_freshness_summary="Supplied snapshot verified.",
                )
            )
        return SimpleNamespace(text="EURUSD H1 structure is bullish with no imminent high-impact events.")

    monkeypatch.setattr(
        "backend.services.ai_intelligence.GeminiIntelligenceService._generate_with_retry",
        fake_generate_with_retry,
    )
    from backend.engines.sentiment_engine import SentimentAnalysisEngine
    _orig_analyze_pair = SentimentAnalysisEngine.analyze_pair

    def _bullish_analyze_pair(self, *args, **kwargs):
        res = _orig_analyze_pair(self, *args, **kwargs)
        res["score"] = 40.0
        return res

    monkeypatch.setattr(
        "backend.engines.sentiment_engine.SentimentAnalysisEngine.analyze_pair",
        _bullish_analyze_pair,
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
        run_resp = client.post(
            "/api/v1/analysis/run",
            json={
                "symbol": "EUR/USD",
                "timeframe": "60",
                "include_mtf": False,
                "policy_overrides": {"EUR": 90.0, "USD": -90.0},
                "institutional_bias_override": "Strongly Bullish EUR / Dovish USD",
                "supplied_candles": candles,
            },
        )
        assert run_resp.status_code == 200
        body = run_resp.json()
        assert body["analysis_only"] is True
        assert body["symbol"] == "EURUSD"
        assert body["timeframe"] == "H1"
        assert body["decision"]["decision"] in ("BUY BIAS", "STRONG BUY BIAS"), f"Got: {body['decision']}"
        assert body["ai_synthesis"]["ai_synthesized"] is True
        signal_id = body["signal_id"]
        history_id = body["history_id"]

        signals_resp = client.get("/api/v1/analysis/signals?limit=5")
        assert signals_resp.status_code == 200
        assert any(s["id"] == signal_id for s in signals_resp.json()["signals"])

        chat_resp = client.post(
            "/api/v1/chat",
            json={"message": "Explain the EURUSD setup", "symbol": "EURUSD"},
        )
        assert chat_resp.status_code == 200
        assert chat_resp.json()["analysis_only"] is True

    session_local = get_session_factory()
    with session_local() as db:
        db.execute(delete(AnalysisHistory).where(AnalysisHistory.id == history_id))
        db.execute(delete(TradingSignal).where(TradingSignal.id == signal_id))
        db.execute(delete(TechnicalAnalysis))
        db.execute(delete(FundamentalAnalysis))
        db.execute(delete(SentimentAnalysis))
        db.commit()