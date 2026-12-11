from backend.engines.technical_engine import TechnicalAnalysisEngine
from backend.engines.trading_intelligence import TradingIntelligenceEngine
from tests.test_technical_engine import _generate_trending_candles


def test_trading_intelligence_generates_valid_buy_plan():
    tech_engine = TechnicalAnalysisEngine(swing_window=2)
    decision_engine = TradingIntelligenceEngine()

    bull_candles = _generate_trending_candles(count=80, direction="up")
    tech_report = tech_engine.analyze("EURUSD", "H1", bull_candles)

    fund_report = {"score": 48.0, "pair_bias": "strong_bullish"}
    sent_report = {"score": 32.0, "classification": "bullish"}
    mtf_report = {"composite_mtf_score": 65.0, "mtf_agreement_pct": 100.0}
    event_risk = {"elevated_event_risk": False, "upcoming_events": []}

    plan = decision_engine.evaluate_opportunity(
        symbol="EURUSD",
        timeframe="H1",
        technical=tech_report,
        fundamental=fund_report,
        sentiment=sent_report,
        mtf=mtf_report,
        event_risk=event_risk,
        candle_freshness_seconds=120.0,
    )

    assert plan["analysis_only"] is True
    assert plan["decision"] in ("BUY BIAS", "STRONG BUY BIAS")
    assert plan["trading_direction"] == "BUY"
    tp = plan["trade_plan"]
    assert tp["entry_zone_low"] < tp["entry_zone_high"]
    assert tp["stop_loss"] < tp["entry_zone_low"]
    assert tp["take_profit_1"] > tp["entry_zone_high"]
    assert tp["take_profit_2"] > tp["take_profit_1"]
    assert tp["risk_reward_ratio"] >= 2.0


def test_trading_intelligence_enforces_no_trade_on_event_risk_or_conflict():
    tech_engine = TechnicalAnalysisEngine(swing_window=2)
    decision_engine = TradingIntelligenceEngine()

    bull_candles = _generate_trending_candles(count=80, direction="up")
    tech_report = tech_engine.analyze("EURUSD", "H1", bull_candles)

    event_blocked = decision_engine.evaluate_opportunity(
        symbol="EURUSD",
        timeframe="H1",
        technical=tech_report,
        fundamental={"score": 40.0},
        sentiment={"score": 25.0},
        event_risk={
            "elevated_event_risk": True,
            "upcoming_events": [
                {"currency": "USD", "title": "FOMC Rate Decision", "impact": "high"}
            ],
        },
    )
    assert event_blocked["decision"] == "NO TRADE"
    assert event_blocked["trading_direction"] == "NONE"
    assert len(event_blocked["no_trade_reasons"]) >= 1

    conflict_blocked = decision_engine.evaluate_opportunity(
        symbol="EURUSD",
        timeframe="H1",
        technical=tech_report,
        fundamental={"score": -55.0},
        sentiment={"score": 0.0},
    )
    assert conflict_blocked["decision"] == "NO TRADE"
    assert any("divergence" in reason.lower() for reason in conflict_blocked["no_trade_reasons"])

def test_trading_intelligence_enforces_70_pct_confidence_gate():
    from backend.engines.trading_intelligence import TradingIntelligenceEngine

    engine = TradingIntelligenceEngine(min_trade_confidence=70.0)
    res = engine.evaluate_opportunity(
        symbol="EURUSD",
        timeframe="H1",
        technical={
            "score": 32.0,
            "indicators": {"last_close": 1.0850, "atr_14": 0.0012, "volatility_regime": "normal"},
            "market_structure": {"latest_swing_low": {"price": 1.0820}},
            "smart_money_concepts": {"order_blocks": []},
        },
        fundamental={"score": 25.0},
        sentiment={"score": 0.0},
        mtf={"composite_mtf_score": 30.0, "mtf_agreement_pct": 66.7},
    )
    assert res["decision"] == "NO TRADE"
    assert res["trading_direction"] == "NONE"
    assert any("70.0%" in reason for reason in res["no_trade_reasons"])
