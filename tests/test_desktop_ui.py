import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop.main import ForexAssistantMainWindow, _build_demo_candles


def test_desktop_main_window_renders_analysis_bundle(monkeypatch):
    monkeypatch.setattr(ForexAssistantMainWindow, "_ensure_backend_running", lambda self: None)
    monkeypatch.setattr(ForexAssistantMainWindow, "refresh_integrations", lambda self: None)
    monkeypatch.setattr(ForexAssistantMainWindow, "refresh_signals", lambda self: None)

    app = QApplication.instance() or QApplication([])
    window = ForexAssistantMainWindow()

    sample_candles = _build_demo_candles("EURUSD", count=60)
    mock_bundle = {
        "symbol": "EURUSD",
        "timeframe": "H1",
        "candle_source": "supplied_snapshot",
        "chart_candles": sample_candles,
        "decision": {
            "decision": "BUY BIAS",
            "composite_score": 41.5,
            "pillar_scores": {
                "technical_score": 55.0,
                "fundamental_score": 35.0,
                "sentiment_score": 20.0,
            },
            "confidence_assessment": {"score": 68.0},
            "no_trade_reasons": [],
            "trade_plan": {
                "entry_zone_low": 1.0840,
                "entry_zone_high": 1.0850,
                "stop_loss": 1.0810,
                "take_profit_1": 1.0905,
                "take_profit_2": 1.0950,
                "risk_reward_ratio": 1.83,
                "invalidation_criteria": "Close below 1.0810 invalidates setup.",
            },
        },
        "ai_synthesis": {
            "report": {
                "executive_summary": "EURUSD H1 bullish alignment verified.",
                "fundamental_explanation": "EUR macro differential supportive.",
                "technical_explanation": "Higher highs and higher lows above EMA20.",
                "sentiment_explanation": "Retail crowd moderately net short.",
                "trade_plan_rationale": "R:R 1.83 above minimum 1.5.",
                "data_freshness_summary": "Snapshot verified.",
                "upcoming_risk_warnings": [],
            }
        },
        "technical": {"smart_money_concepts": {"order_blocks": [], "fair_value_gaps": []}},
        "multi_timeframe": None,
        "fundamental": {"pair_bias": "bullish"},
        "sentiment": {"classification": "bullish"},
        "event_risk": {"upcoming_events": []},
    }

    window._on_analysis_complete(mock_bundle)
    assert window.overview_view.decision_badge.text() == "BUY BIAS"
    assert window.stack.count() == 10
    window.close()