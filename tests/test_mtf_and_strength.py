from backend.engines.mtf_and_strength_engine import MultiTimeframeAndStrengthEngine
from tests.test_technical_engine import _generate_trending_candles


def test_multi_timeframe_confluence_aligned_and_conflicting():
    engine = MultiTimeframeAndStrengthEngine()
    up_candles = _generate_trending_candles(count=80, direction="up")
    down_candles = _generate_trending_candles(count=80, direction="down")

    aligned = engine.analyze_multi_timeframe(
        "EURUSD",
        {"D1": up_candles, "H4": up_candles, "H1": up_candles},
    )
    assert aligned["overall_mtf_bias"] == "bullish"
    assert aligned["mtf_agreement_pct"] == 100.0
    assert aligned["conflicts"] == []

    divergent = engine.analyze_multi_timeframe(
        "EURUSD",
        {"D1": up_candles, "H4": up_candles, "M15": down_candles},
    )
    assert len(divergent["conflicts"]) == 1
    assert divergent["mtf_agreement_pct"] < 100.0


def test_currency_strength_rankings():
    engine = MultiTimeframeAndStrengthEngine()
    up_candles = _generate_trending_candles(count=80, direction="up")
    down_candles = _generate_trending_candles(count=80, direction="down")

    # EUR strongest (+S across 3 pairs), GBP neutral (0), USD weakest (-S across 3 pairs)
    basket = {
        "EURUSD": up_candles,
        "EURGBP": up_candles,
        "EURJPY": up_candles,
        "GBPUSD": up_candles,
        "USDJPY": down_candles,
    }
    strength = engine.compute_currency_strength(basket, timeframe="H4")
    assert strength["strongest_currency"] == "EUR"
    assert strength["weakest_currency"] == "USD"
    eur_row = next(r for r in strength["rankings"] if r["currency"] == "EUR")
    usd_row = next(r for r in strength["rankings"] if r["currency"] == "USD")
    assert eur_row["strength_score"] > 25.0
    assert usd_row["strength_score"] < -25.0