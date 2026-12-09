from datetime import datetime, timezone
from typing import Any

from backend.engines.technical_engine import TechnicalAnalysisEngine
from backend.services.normalizer import (
    TimeframeCode,
    normalize_symbol,
    normalize_timeframe,
    split_currency_pair,
)

MAJOR_CURRENCIES: tuple[str, ...] = (
    "USD",
    "EUR",
    "GBP",
    "JPY",
    "CHF",
    "CAD",
    "AUD",
    "NZD",
)

TIMEFRAME_WEIGHTS: dict[TimeframeCode, float] = {
    "MN1": 1.35,
    "W1": 1.30,
    "D1": 1.25,
    "H4": 1.15,
    "H1": 1.00,
    "M30": 0.85,
    "M15": 0.75,
    "M5": 0.60,
    "M1": 0.50,
}


class MultiTimeframeAndStrengthEngine:
    """Computes multi-timeframe confluence and G8 relative currency strength."""

    def __init__(self, tech_engine: TechnicalAnalysisEngine | None = None) -> None:
        self.tech_engine = tech_engine or TechnicalAnalysisEngine()

    def analyze_multi_timeframe(
        self,
        symbol: str,
        candles_by_timeframe: dict[str, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        """
        Run TechnicalAnalysisEngine across multiple timeframes for one symbol and
        compute weighted confluence score, directional agreement %, and conflicts.
        """
        canonical_symbol = normalize_symbol(symbol)
        if not candles_by_timeframe:
            raise ValueError("candles_by_timeframe must contain at least one timeframe.")

        per_tf_results: dict[TimeframeCode, dict[str, Any]] = {}
        weighted_sum = 0.0
        total_weight = 0.0

        for raw_tf, candles in candles_by_timeframe.items():
            tf_code = normalize_timeframe(raw_tf)
            analysis = self.tech_engine.analyze(canonical_symbol, tf_code, candles)
            per_tf_results[tf_code] = analysis

            weight = TIMEFRAME_WEIGHTS.get(tf_code, 1.0)
            weighted_sum += float(analysis["score"]) * weight
            total_weight += weight

        composite_score = round(weighted_sum / total_weight, 2) if total_weight > 0 else 0.0

        if composite_score >= 25.0:
            overall_bias = "bullish"
        elif composite_score <= -25.0:
            overall_bias = "bearish"
        else:
            overall_bias = "neutral"

        directions = [res["trend_direction"] for res in per_tf_results.values()]
        bull_count = sum(1 for d in directions if d == "bullish")
        bear_count = sum(1 for d in directions if d == "bearish")
        neutral_count = sum(1 for d in directions if d == "neutral")
        total_tfs = len(directions)

        dominant_count = max(bull_count, bear_count) if overall_bias != "neutral" else neutral_count
        agreement_pct = round((dominant_count / total_tfs) * 100.0, 2) if total_tfs > 0 else 0.0

        conflicts: list[str] = []
        if bull_count > 0 and bear_count > 0:
            bull_tfs = [tf for tf, r in per_tf_results.items() if r["trend_direction"] == "bullish"]
            bear_tfs = [tf for tf, r in per_tf_results.items() if r["trend_direction"] == "bearish"]
            conflicts.append(
                f"Directional divergence: {', '.join(bull_tfs)} bullish vs {', '.join(bear_tfs)} bearish."
            )

        return {
            "symbol": canonical_symbol,
            "analyzed_at_utc": datetime.now(timezone.utc).isoformat(),
            "timeframes_evaluated": list(per_tf_results.keys()),
            "overall_mtf_bias": overall_bias,
            "composite_mtf_score": composite_score,
            "mtf_agreement_pct": agreement_pct,
            "breakdown": {
                "bullish_count": bull_count,
                "bearish_count": bear_count,
                "neutral_count": neutral_count,
            },
            "conflicts": conflicts,
            "timeframe_details": per_tf_results,
        }

    def compute_currency_strength(
        self,
        candles_by_symbol: dict[str, list[dict[str, Any]]],
        timeframe: str = "H4",
    ) -> dict[str, Any]:
        """
        Calculate relative strength (-100 to +100) for each G8 currency by aggregating
        pair technical scores across all provided cross pairs.
        """
        tf_code = normalize_timeframe(timeframe)
        if not candles_by_symbol:
            raise ValueError("candles_by_symbol cannot be empty.")

        currency_scores: dict[str, list[float]] = {ccy: [] for ccy in MAJOR_CURRENCIES}
        pair_summaries: dict[str, dict[str, Any]] = {}

        for raw_sym, candles in candles_by_symbol.items():
            canonical = normalize_symbol(raw_sym)
            base_ccy, quote_ccy = split_currency_pair(canonical)
            analysis = self.tech_engine.analyze(canonical, tf_code, candles)
            pair_score = float(analysis["score"])

            pair_summaries[canonical] = {
                "score": pair_score,
                "trend_direction": analysis["trend_direction"],
            }

            if base_ccy in currency_scores:
                currency_scores[base_ccy].append(pair_score)
            if quote_ccy in currency_scores:
                currency_scores[quote_ccy].append(-pair_score)

        rankings: list[dict[str, Any]] = []
        for ccy in MAJOR_CURRENCIES:
            vals = currency_scores[ccy]
            avg_strength = round(sum(vals) / len(vals), 2) if vals else 0.0
            if avg_strength >= 25.0:
                label = "strong"
            elif avg_strength <= -25.0:
                label = "weak"
            else:
                label = "neutral"

            rankings.append(
                {
                    "currency": ccy,
                    "strength_score": avg_strength,
                    "classification": label,
                    "pairs_sampled": len(vals),
                }
            )

        rankings.sort(key=lambda item: item["strength_score"], reverse=True)

        return {
            "timeframe": tf_code,
            "calculated_at_utc": datetime.now(timezone.utc).isoformat(),
            "strongest_currency": rankings[0]["currency"],
            "weakest_currency": rankings[-1]["currency"],
            "rankings": rankings,
            "pair_scores": pair_summaries,
        }