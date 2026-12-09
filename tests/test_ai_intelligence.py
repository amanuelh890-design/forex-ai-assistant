from types import SimpleNamespace

from google.genai import errors as genai_errors

from backend.db.session import get_session_factory
from backend.engines.technical_engine import TechnicalAnalysisEngine
from backend.engines.trading_intelligence import TradingIntelligenceEngine
from backend.services.ai_intelligence import (
    GeminiIntelligenceService,
    StructuredTradingReport,
)
from tests.test_technical_engine import _generate_trending_candles


def _sample_decision_bundle():
    tech_engine = TechnicalAnalysisEngine(swing_window=2)
    ti_engine = TradingIntelligenceEngine()
    candles = _generate_trending_candles(count=80, direction="up")
    tech = tech_engine.analyze("EURUSD", "H1", candles)
    fund = {"score": 45.0, "pair_bias": "strong_bullish", "analyst_interpretation": "ECB hawkish vs Fed dovish."}
    sent = {"score": 30.0, "classification": "bullish"}
    decision = ti_engine.evaluate_opportunity("EURUSD", "H1", tech, fund, sent)
    return decision, tech, fund, sent


def test_ai_intelligence_structured_synthesis_and_fallback(monkeypatch):
    decision, tech, fund, sent = _sample_decision_bundle()
    ai_svc = GeminiIntelligenceService(max_retries=1)

    mock_report = StructuredTradingReport(
        symbol="EURUSD",
        timeframe="H1",
        decision=decision["decision"],
        executive_summary="EURUSD shows aligned bullish technical and macro momentum.",
        fundamental_explanation="ECB policy stance outpaces Fed expectations.",
        technical_explanation="H1 structure prints higher highs and higher lows above EMA20/50.",
        sentiment_explanation="Retail crowd remains net short while news flow favors EUR.",
        conflicting_signals=[],
        upcoming_risk_warnings=[],
        trade_plan_rationale="Pullback entry into H1 bullish structure with R:R >= 1.8.",
        data_freshness_summary="Candles current within 2 minutes.",
    )

    monkeypatch.setattr(
        ai_svc,
        "_generate_with_retry",
        lambda **kwargs: SimpleNamespace(parsed=mock_report),
    )

    res = ai_svc.synthesize_structured_report(decision, tech, fund, sent)
    assert res["ai_synthesized"] is True
    assert res["report"]["symbol"] == "EURUSD"
    assert res["report"]["decision"] == decision["decision"]

    def raise_api_error(**kwargs):
        raise genai_errors.APIError(503, {"error": {"message": "Overloaded"}})

    monkeypatch.setattr(ai_svc, "_generate_with_retry", raise_api_error)
    fallback_res = ai_svc.synthesize_structured_report(decision, tech, fund, sent)
    assert fallback_res["ai_synthesized"] is False
    assert fallback_res["report"]["decision"] == decision["decision"]


def test_ai_intelligence_chat_with_tools(monkeypatch):
    ai_svc = GeminiIntelligenceService(max_retries=1)
    captured_tools = []

    def fake_generate(**kwargs):
        config = kwargs["config"]
        captured_tools.extend(config.tools or [])
        return SimpleNamespace(text="Based on verified EURUSD data, H1 structure is bullish.")

    monkeypatch.setattr(ai_svc, "_generate_with_retry", fake_generate)

    session_local = get_session_factory()
    with session_local() as db:
        reply = ai_svc.answer_natural_language_query(db, "What is the current EURUSD outlook?")
        assert reply["status"] == "ok"
        assert reply["analysis_only"] is True
        assert "EURUSD" in reply["answer"]
        assert len(captured_tools) == 5