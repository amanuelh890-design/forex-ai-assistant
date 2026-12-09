import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import EconomicEvent, NewsArticle
from backend.services.normalizer import normalize_symbol, split_currency_pair

FundamentalOutlook = Literal[
    "strong_bullish",
    "bullish",
    "neutral",
    "bearish",
    "strong_bearish",
]

CENTRAL_BANK_MAP: dict[str, str] = {
    "USD": "Federal Reserve (Fed)",
    "EUR": "European Central Bank (ECB)",
    "GBP": "Bank of England (BoE)",
    "JPY": "Bank of Japan (BoJ)",
    "CHF": "Swiss National Bank (SNB)",
    "CAD": "Bank of Canada (BoC)",
    "AUD": "Reserve Bank of Australia (RBA)",
    "NZD": "Reserve Bank of New Zealand (RBNZ)",
}

_INVERSE_BULLISH_KEYWORDS: tuple[str, ...] = (
    "unemployment",
    "jobless",
    "claims",
)

_MACRO_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "monetary_policy": ("interest rate", "rate decision", "fomc", "ecb", "boe", "boj", "monetary policy"),
    "inflation": ("cpi", "consumer price", "ppi", "producer price", "pce", "inflation"),
    "employment": ("nonfarm", "non-farm", "payroll", "nfp", "unemployment", "employment", "jobless"),
    "growth": ("gdp", "gross domestic", "industrial production"),
    "consumption_sentiment": ("retail sales", "pmi", "purchasing managers", "consumer confidence", "sentiment"),
}

_IMPACT_WEIGHTS: dict[str, float] = {
    "high": 1.0,
    "medium": 0.5,
    "low": 0.2,
}


def parse_macro_numeric(raw: str | None) -> float | None:
    """Extract numeric magnitude from strings like '2.8%', '215K', '-0.4%', or '1.2B'."""
    if raw is None:
        return None
    cleaned = raw.strip().replace(",", "")
    match = re.search(r"([+-]?\d+(?:\.\d+)?)\s*([KMBTkmbt]?)", cleaned)
    if not match:
        return None
    value = float(match.group(1))
    suffix = match.group(2).upper()
    multipliers = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
    return value * multipliers.get(suffix, 1.0)


def classify_fundamental_outlook(score: float) -> FundamentalOutlook:
    """Map numeric score (-100 to +100) into the 5-tier fundamental outlook."""
    if score >= 45.0:
        return "strong_bullish"
    if score >= 15.0:
        return "bullish"
    if score <= -45.0:
        return "strong_bearish"
    if score <= -15.0:
        return "bearish"
    return "neutral"


def _categorize_event_title(title: str) -> str:
    lower = title.lower()
    for category, keywords in _MACRO_CATEGORY_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return category
    return "other_macro"


class FundamentalAnalysisEngine:
    """Deterministic macro and central-bank fundamental analysis engine."""

    def evaluate_currency(
        self,
        db: Session,
        currency: str,
        lookback_days: int = 14,
        lookahead_hours: int = 48,
        policy_stance_override: float | None = None,
        reference_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """
        Compute fundamental outlook for a single currency using verified Neon DB
        economic releases, upcoming scheduled catalysts, and recent macro news.
        """
        ccy = currency.strip().upper()
        now_utc = reference_utc or datetime.now(timezone.utc)
        start_utc = now_utc - timedelta(days=max(1, lookback_days))
        horizon_utc = now_utc + timedelta(hours=max(1, lookahead_hours))

        stmt = (
            select(EconomicEvent)
            .where(
                EconomicEvent.currency == ccy,
                EconomicEvent.scheduled_at_utc >= start_utc,
                EconomicEvent.scheduled_at_utc <= horizon_utc,
            )
            .order_by(EconomicEvent.scheduled_at_utc.desc())
        )
        events = db.execute(stmt).scalars().all()

        released_verified: list[dict[str, Any]] = []
        upcoming_catalysts: list[dict[str, Any]] = []
        weighted_surprise_sum = 0.0
        total_weight = 0.0

        for ev in events:
            if ev.scheduled_at_utc > now_utc or ev.actual_value is None:
                if ev.scheduled_at_utc >= now_utc:
                    upcoming_catalysts.append(
                        {
                            "title": ev.title,
                            "impact": ev.impact,
                            "scheduled_at_utc": ev.scheduled_at_utc.isoformat(),
                            "forecast": ev.forecast_value,
                            "previous": ev.previous_value,
                        }
                    )
                continue

            actual_num = parse_macro_numeric(ev.actual_value)
            benchmark_num = parse_macro_numeric(ev.forecast_value)
            benchmark_type = "forecast"
            if benchmark_num is None:
                benchmark_num = parse_macro_numeric(ev.previous_value)
                benchmark_type = "previous"

            category = _categorize_event_title(ev.title)
            impact_w = _IMPACT_WEIGHTS.get(ev.impact.lower(), 0.2)
            age_hours = max(0.0, (now_utc - ev.scheduled_at_utc).total_seconds() / 3600.0)
            recency_w = math.exp(-age_hours / 168.0)
            combined_w = impact_w * recency_w

            directional_signal = 0.0
            surprise_label = "inline"

            if actual_num is not None and benchmark_num is not None:
                diff = actual_num - benchmark_num
                scale = max(abs(benchmark_num), 0.1)
                normalized_delta = max(-1.0, min(1.0, diff / scale))

                is_inverse = any(kw in ev.title.lower() for kw in _INVERSE_BULLISH_KEYWORDS)
                directional_signal = -normalized_delta if is_inverse else normalized_delta

                if directional_signal > 0.05:
                    surprise_label = "bullish_surprise"
                elif directional_signal < -0.05:
                    surprise_label = "bearish_surprise"

                weighted_surprise_sum += directional_signal * 100.0 * combined_w
                total_weight += combined_w

            released_verified.append(
                {
                    "title": ev.title,
                    "category": category,
                    "impact": ev.impact,
                    "scheduled_at_utc": ev.scheduled_at_utc.isoformat(),
                    "actual": ev.actual_value,
                    "forecast": ev.forecast_value,
                    "previous": ev.previous_value,
                    "benchmark_used": benchmark_type,
                    "surprise_classification": surprise_label,
                    "source": ev.source,
                }
            )

        news_stmt = (
            select(NewsArticle)
            .where(NewsArticle.published_at_utc >= start_utc)
            .order_by(NewsArticle.published_at_utc.desc())
            .limit(25)
        )
        all_recent_news = db.execute(news_stmt).scalars().all()
        matching_news = [
            {
                "headline": art.headline,
                "source": art.source,
                "published_at_utc": art.published_at_utc.isoformat(),
            }
            for art in all_recent_news
            if ccy in (art.currencies_mentioned or [])
        ][:5]

        macro_score = (weighted_surprise_sum / total_weight) if total_weight > 0 else 0.0
        if policy_stance_override is not None:
            clamped_stance = max(-100.0, min(100.0, float(policy_stance_override)))
            final_score = 0.65 * macro_score + 0.35 * clamped_stance if total_weight > 0 else clamped_stance
        else:
            final_score = macro_score

        final_score = round(max(-100.0, min(100.0, final_score)), 2)
        outlook = classify_fundamental_outlook(final_score)

        return {
            "currency": ccy,
            "central_bank": CENTRAL_BANK_MAP.get(ccy, f"{ccy} Central Bank"),
            "outlook": outlook,
            "score": final_score,
            "data_available": bool(released_verified or policy_stance_override is not None),
            "verified_economic_data": {
                "released_events_count": len(released_verified),
                "released_events": released_verified[:10],
                "recent_news_count": len(matching_news),
                "recent_news": matching_news,
            },
            "upcoming_catalysts": upcoming_catalysts[:8],
        }

    def analyze_pair(
        self,
        db: Session,
        symbol: str,
        lookback_days: int = 14,
        lookahead_hours: int = 48,
        policy_overrides: dict[str, float] | None = None,
        reference_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """Compare base vs. quote currency fundamentals to derive relative pair bias."""
        canonical_symbol = normalize_symbol(symbol)
        base_ccy, quote_ccy = split_currency_pair(canonical_symbol)
        overrides = policy_overrides or {}
        now_utc = reference_utc or datetime.now(timezone.utc)

        base_eval = self.evaluate_currency(
            db,
            base_ccy,
            lookback_days=lookback_days,
            lookahead_hours=lookahead_hours,
            policy_stance_override=overrides.get(base_ccy),
            reference_utc=now_utc,
        )
        quote_eval = self.evaluate_currency(
            db,
            quote_ccy,
            lookback_days=lookback_days,
            lookahead_hours=lookahead_hours,
            policy_stance_override=overrides.get(quote_ccy),
            reference_utc=now_utc,
        )

        pair_score = round(
            max(-100.0, min(100.0, float(base_eval["score"]) - float(quote_eval["score"]))),
            2,
        )
        pair_bias = classify_fundamental_outlook(pair_score)

        high_impact_upcoming = [
            ev
            for ev in (base_eval["upcoming_catalysts"] + quote_eval["upcoming_catalysts"])
            if ev["impact"] == "high"
        ]

        if not base_eval["data_available"] and not quote_eval["data_available"]:
            interpretation = (
                f"No verified economic releases or central bank policy overrides are currently stored "
                f"for {base_ccy} or {quote_ccy}; fundamental bias defaults to neutral until data is ingested."
            )
        else:
            interpretation = (
                f"{base_ccy} ({base_eval['central_bank']}) is classified as {base_eval['outlook']} "
                f"(score {base_eval['score']}) versus {quote_ccy} ({quote_eval['central_bank']}) "
                f"classified as {quote_eval['outlook']} (score {quote_eval['score']}), yielding a "
                f"relative {canonical_symbol} bias of {pair_bias} ({pair_score}). "
                f"High-impact upcoming events in next {lookahead_hours}h: {len(high_impact_upcoming)}."
            )

        return {
            "symbol": canonical_symbol,
            "analyzed_at_utc": now_utc.isoformat(),
            "base_currency": base_eval,
            "quote_currency": quote_eval,
            "pair_bias": pair_bias,
            "score": pair_score,
            "high_impact_upcoming_count": len(high_impact_upcoming),
            "analyst_interpretation": interpretation,
        }