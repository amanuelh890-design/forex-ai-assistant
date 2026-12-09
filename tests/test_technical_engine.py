from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.engines.technical_engine import TechnicalAnalysisEngine


def _generate_trending_candles(count: int = 80, direction: str = "up") -> list[dict]:
    start = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    price = 1.08000
    step = 0.00035 if direction == "up" else -0.00035

    for i in range(count):
        wave = -step * 2.2 if (i % 10 in (7, 8)) else step
        open_p = price
        close_p = round(open_p + wave, 5)
        high_p = round(max(open_p, close_p) + 0.00025, 5)
        low_p = round(min(open_p, close_p) - 0.00025, 5)
        candles.append(
            {
                "open_time_utc": start + timedelta(hours=i),
                "open": Decimal(str(open_p)),
                "high": Decimal(str(high_p)),
                "low": Decimal(str(low_p)),
                "close": Decimal(str(close_p)),
                "tick_volume": 1200 + i * 5,
            }
        )
        price = close_p
    return candles


def test_technical_engine_bullish_and_bearish_structure():
    engine = TechnicalAnalysisEngine(swing_window=2)

    bull_candles = _generate_trending_candles(count=80, direction="up")
    bull_result = engine.analyze("EUR/USD", "60", bull_candles)

    assert bull_result["symbol"] == "EURUSD"
    assert bull_result["timeframe"] == "H1"
    assert bull_result["trend_direction"] == "bullish"
    assert bull_result["score"] > 25.0
    assert "ema_20" in bull_result["indicators"]
    assert "rsi_14" in bull_result["indicators"]
    assert "atr_14" in bull_result["indicators"]
    assert "fibonacci" in bull_result["key_levels"]

    bear_candles = _generate_trending_candles(count=80, direction="down")
    bear_result = engine.analyze("GBPUSD", "H4", bear_candles)
    assert bear_result["trend_direction"] == "bearish"
    assert bear_result["score"] < -25.0


def test_technical_engine_rejects_insufficient_candles():
    engine = TechnicalAnalysisEngine()
    short_series = _generate_trending_candles(count=10, direction="up")
    with pytest.raises(ValueError, match="Insufficient candles"):
        engine.analyze("EURUSD", "H1", short_series)