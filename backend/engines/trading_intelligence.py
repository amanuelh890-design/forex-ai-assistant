from datetime import datetime, timezone
from typing import Any, Literal

from backend.services.normalizer import normalize_symbol, normalize_timeframe

TradeDecisionLabel = Literal[
    "STRONG BUY BIAS",
    "BUY BIAS",
    "NEUTRAL",
    "SELL BIAS",
    "STRONG SELL BIAS",
    "NO TRADE",
]


class TradingIntelligenceEngine:
    """Deterministic multi-factor decision and risk-level synthesis engine."""

    def __init__(
        self,
        min_risk_reward: float = 2.0,
        min_mtf_agreement_pct: float = 50.0,
        max_candle_age_seconds: float = 14400.0,
        min_trade_confidence: float = 70.0,
    ) -> None:
        self.min_risk_reward = min_risk_reward
        self.min_mtf_agreement_pct = min_mtf_agreement_pct
        self.max_candle_age_seconds = max_candle_age_seconds
        self.min_trade_confidence = min_trade_confidence

    @staticmethod
    def _compute_trade_levels(
        direction: Literal["BUY", "SELL"],
        technical: dict[str, Any],
        digits: int = 5,
    ) -> dict[str, Any]:
        """
        Compute entry zone, structural/ATR stop-loss, TP1, TP2, and R:R ratio
        deterministically from verified price action and ATR(14).
        """
        indicators = technical["indicators"]
        structure = technical["market_structure"]
        smc = technical.get("smart_money_concepts", {})

        last_close = float(indicators["last_close"])
        atr = max(float(indicators["atr_14"]), 1e-6)

        if direction == "BUY":
            bull_obs = [ob for ob in smc.get("order_blocks", []) if ob["type"] == "bullish_ob"]
            if bull_obs and bull_obs[-1]["zone_high"] <= last_close:
                entry_low = float(bull_obs[-1]["zone_low"])
                entry_high = float(bull_obs[-1]["zone_high"])
            else:
                entry_low = last_close - 0.35 * atr
                entry_high = last_close + 0.10 * atr

            entry_mid = (entry_low + entry_high) / 2.0
            last_sl = structure.get("latest_swing_low")
            structural_sl = (float(last_sl["price"]) - 0.35 * atr) if last_sl else (entry_mid - 1.5 * atr)
            min_sl = entry_mid - 2.5 * atr
            max_sl = entry_mid - 0.8 * atr
            stop_loss = max(min_sl, min(max_sl, structural_sl))

            risk = max(entry_mid - stop_loss, 1e-6)
            tp1 = entry_mid + 2.0 * risk
            tp2 = entry_mid + 3.5 * risk
            invalidation = (
                f"Invalidated on a confirmed candle close below {round(stop_loss, digits)} "
                f"(below protected swing low / bullish order block)."
            )
        else:
            bear_obs = [ob for ob in smc.get("order_blocks", []) if ob["type"] == "bearish_ob"]
            if bear_obs and bear_obs[-1]["zone_low"] >= last_close:
                entry_low = float(bear_obs[-1]["zone_low"])
                entry_high = float(bear_obs[-1]["zone_high"])
            else:
                entry_low = last_close - 0.10 * atr
                entry_high = last_close + 0.35 * atr

            entry_mid = (entry_low + entry_high) / 2.0
            last_sh = structure.get("latest_swing_high")
            structural_sl = (float(last_sh["price"]) + 0.35 * atr) if last_sh else (entry_mid + 1.5 * atr)
            min_sl = entry_mid + 0.8 * atr
            max_sl = entry_mid + 2.5 * atr
            stop_loss = min(max_sl, max(min_sl, structural_sl))

            risk = max(stop_loss - entry_mid, 1e-6)
            tp1 = entry_mid - 2.0 * risk
            tp2 = entry_mid - 3.5 * risk
            invalidation = (
                f"Invalidated on a confirmed candle close above {round(stop_loss, digits)} "
                f"(above protected swing high / bearish order block)."
            )

        rr_ratio = round(abs(tp1 - entry_mid) / risk, 2)
        return {
            "entry_zone_low": round(min(entry_low, entry_high), digits),
            "entry_zone_high": round(max(entry_low, entry_high), digits),
            "stop_loss": round(stop_loss, digits),
            "take_profit_1": round(tp1, digits),
            "take_profit_2": round(tp2, digits),
            "risk_reward_ratio": rr_ratio,
            "invalidation_criteria": invalidation,
        }

    def evaluate_opportunity(
        self,
        symbol: str,
        timeframe: str,
        technical: dict[str, Any],
        fundamental: dict[str, Any],
        sentiment: dict[str, Any],
        mtf: dict[str, Any] | None = None,
        event_risk: dict[str, Any] | None = None,
        candle_freshness_seconds: float | None = None,
        digits: int = 5,
    ) -> dict[str, Any]:
        """
        Synthesize all analytical engines into a disciplined, risk-gated trading plan.
        """
        canonical_symbol = normalize_symbol(symbol)
        canonical_tf = normalize_timeframe(timeframe)
        now_utc = datetime.now(timezone.utc)

        tech_score = float(technical.get("score", 0.0))
        fund_score = float(fundamental.get("score", 0.0))
        sent_score = float(sentiment.get("score", 0.0))
        mtf_score = float(mtf["composite_mtf_score"]) if mtf else tech_score
        mtf_agreement = float(mtf["mtf_agreement_pct"]) if mtf else 100.0

        blended_tech = 0.60 * tech_score + 0.40 * mtf_score
        weighted_score = round(
            0.45 * blended_tech + 0.35 * fund_score + 0.20 * sent_score,
            2,
        )

        no_trade_reasons: list[str] = []

        if candle_freshness_seconds is not None and candle_freshness_seconds > self.max_candle_age_seconds:
            no_trade_reasons.append(
                f"Stale market candle data ({round(candle_freshness_seconds)}s old exceeds limit)."
            )

        if event_risk and event_risk.get("elevated_event_risk"):
            imminent_high = [
                ev for ev in event_risk.get("upcoming_events", []) if ev.get("impact") == "high"
            ]
            if imminent_high:
                titles = ", ".join(f"{e['currency']} {e['title']}" for e in imminent_high[:2])
                no_trade_reasons.append(f"Upcoming high-impact economic event risk: {titles}.")

        if mtf and mtf_agreement < self.min_mtf_agreement_pct:
            no_trade_reasons.append(
                f"Low multi-timeframe directional agreement ({mtf_agreement}% < {self.min_mtf_agreement_pct}%)."
            )

        if (tech_score >= 35.0 and fund_score <= -35.0) or (tech_score <= -35.0 and fund_score >= 35.0):
            no_trade_reasons.append(
                f"Severe Technical ({tech_score}) vs. Fundamental ({fund_score}) divergence."
            )

        vol_regime = technical.get("indicators", {}).get("volatility_regime", "normal")

        if weighted_score >= 45.0:
            raw_decision: TradeDecisionLabel = "STRONG BUY BIAS"
            direction: Literal["BUY", "SELL", "NONE"] = "BUY"
        elif weighted_score >= 18.0:
            raw_decision = "BUY BIAS"
            direction = "BUY"
        elif weighted_score <= -45.0:
            raw_decision = "STRONG SELL BIAS"
            direction = "SELL"
        elif weighted_score <= -18.0:
            raw_decision = "SELL BIAS"
            direction = "SELL"
        else:
            raw_decision = "NEUTRAL"
            direction = "NONE"

        levels: dict[str, Any] = {
            "entry_zone_low": None,
            "entry_zone_high": None,
            "stop_loss": None,
            "take_profit_1": None,
            "take_profit_2": None,
            "risk_reward_ratio": None,
            "invalidation_criteria": "No active directional setup; wait for clearer multi-pillar alignment.",
        }

        if direction in ("BUY", "SELL"):
            levels = self._compute_trade_levels(direction, technical, digits=digits)
            if (levels["risk_reward_ratio"] or 0.0) < self.min_risk_reward:
                no_trade_reasons.append(
                    f"Risk/reward ratio ({levels['risk_reward_ratio']}) below minimum {self.min_risk_reward}."
                )

        pillar_signs = [
            1 if blended_tech > 10 else (-1 if blended_tech < -10 else 0),
            1 if fund_score > 10 else (-1 if fund_score < -10 else 0),
            1 if sent_score > 10 else (-1 if sent_score < -10 else 0),
        ]
        active_signs = [s for s in pillar_signs if s != 0]
        if active_signs and all(s == active_signs[0] for s in active_signs):
            pillar_alignment_bonus = 15.0 * len(active_signs)
        else:
            pillar_alignment_bonus = 5.0

        pre_gate_confidence = (
            min(40.0, abs(weighted_score) * 0.65)
            + pillar_alignment_bonus
            + (mtf_agreement * 0.15)
            - (15.0 if vol_regime == "high" else 0.0)
            - (25.0 if no_trade_reasons else 0.0)
        )
        confidence_score = round(max(0.0, min(100.0, pre_gate_confidence)), 2)

        if direction in ("BUY", "SELL") and confidence_score <= self.min_trade_confidence:
            no_trade_reasons.append(
                f"Trade confidence ({confidence_score:.2f}% <= {self.min_trade_confidence:.1f}%) below institutional threshold."
            )
            confidence_score = round(max(0.0, confidence_score - 15.0), 2)

        if no_trade_reasons:
            final_decision: TradeDecisionLabel = "NO TRADE"
            final_direction: Literal["BUY", "SELL", "NONE"] = "NONE"
            levels = {
                "entry_zone_low": None,
                "entry_zone_high": None,
                "stop_loss": None,
                "take_profit_1": None,
                "take_profit_2": None,
                "risk_reward_ratio": None,
                "invalidation_criteria": "No active directional setup; wait for >70% multi-pillar confidence.",
            }
        else:
            final_decision = raw_decision
            final_direction = direction

        return {
            "symbol": canonical_symbol,
            "analysis_timeframe": canonical_tf,
            "evaluated_at_utc": now_utc.isoformat(),
            "analysis_only": True,
            "decision": final_decision,
            "trading_direction": final_direction,
            "composite_score": weighted_score,
            "pillar_scores": {
                "technical_score": tech_score,
                "mtf_composite_score": mtf_score,
                "mtf_agreement_pct": mtf_agreement,
                "fundamental_score": fund_score,
                "sentiment_score": sent_score,
            },
            "volatility_regime": vol_regime,
            "trade_plan": levels,
            "upcoming_economic_risks": (
                event_risk.get("upcoming_events", []) if event_risk else []
            ),
            "no_trade_reasons": no_trade_reasons,
            "confidence_assessment": {
                "score": confidence_score,
                "calibration_status": "heuristic_baseline_uncalibrated",
                "note": "Reflects deterministic multi-pillar alignment; calibrated against historical outcomes in Phase 6.",
            },
        }