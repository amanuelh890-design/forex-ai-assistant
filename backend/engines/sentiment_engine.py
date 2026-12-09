from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import ForexSymbol, NewsArticle, SentimentAnalysis
from backend.services.normalizer import normalize_symbol, split_currency_pair

SentimentClassification = Literal[
    "strong_bullish",
    "bullish",
    "neutral",
    "bearish",
    "strong_bearish",
]

_BULLISH_LEXICON: dict[str, float] = {
    "hawkish": 2.0,
    "rate hike": 2.0,
    "tightening": 1.5,
    "beat": 1.5,
    "beats": 1.5,
    "surge": 1.5,
    "surges": 1.5,
    "strong": 1.0,
    "stronger": 1.2,
    "expansion": 1.2,
    "optimism": 1.0,
    "rally": 1.2,
    "resilient": 1.2,
    "hotter": 1.3,
}

_BEARISH_LEXICON: dict[str, float] = {
    "dovish": -2.0,
    "rate cut": -2.0,
    "easing": -1.5,
    "miss": -1.5,
    "misses": -1.5,
    "plunge": -1.5,
    "plunges": -1.5,
    "weak": -1.0,
    "weaker": -1.2,
    "contraction": -1.5,
    "recession": -2.0,
    "slump": -1.5,
    "selloff": -1.2,
    "cooler": -1.2,
}


def classify_sentiment(score: float) -> SentimentClassification:
    """Map numeric sentiment score (-100 to +100) into the 5-tier classification."""
    if score >= 45.0:
        return "strong_bullish"
    if score >= 15.0:
        return "bullish"
    if score <= -45.0:
        return "strong_bearish"
    if score <= -15.0:
        return "bearish"
    return "neutral"


def score_financial_text(text: str) -> float:
    """Score a financial news headline/summary on a bounded [-1.0, +1.0] scale."""
    lower = f" {text.lower()} "
    raw = 0.0
    for phrase, weight in _BULLISH_LEXICON.items():
        if phrase in lower:
            raw += weight
    for phrase, weight in _BEARISH_LEXICON.items():
        if phrase in lower:
            raw += weight
    return max(-1.0, min(1.0, raw / 3.0))


class SentimentAnalysisEngine:
    """Deterministic multi-source sentiment engine separating retail vs. institutional signals."""

    def analyze_pair(
        self,
        db: Session,
        symbol: str,
        retail_outlook_live: dict[str, Any] | None = None,
        institutional_bias_override: str | None = None,
        lookback_hours: int = 72,
        reference_utc: datetime | None = None,
    ) -> dict[str, Any]:
        """
        Evaluate pair sentiment using live/stored retail positioning, historical sentiment
        changes, institutional bias (when provided), and verified financial news.
        """
        canonical_symbol = normalize_symbol(symbol)
        base_ccy, quote_ccy = split_currency_pair(canonical_symbol)
        now_utc = reference_utc or datetime.now(timezone.utc)
        cutoff_utc = now_utc - timedelta(hours=max(1, lookback_hours))

        sym_row = db.execute(
            select(ForexSymbol).where(ForexSymbol.symbol == canonical_symbol)
        ).scalar_one_or_none()

        historical_rows: list[SentimentAnalysis] = []
        if sym_row is not None:
            hist_stmt = (
                select(SentimentAnalysis)
                .where(SentimentAnalysis.symbol_id == sym_row.id)
                .order_by(SentimentAnalysis.data_timestamp_utc.desc())
                .limit(5)
            )
            historical_rows = list(db.execute(hist_stmt).scalars().all())

        retail_long_pct: float | None = None
        retail_short_pct: float | None = None
        retail_timestamp_utc: str | None = None
        retail_source: str | None = None

        if retail_outlook_live and retail_outlook_live.get("long_percentage") is not None:
            retail_long_pct = float(retail_outlook_live["long_percentage"])
            retail_short_pct = float(retail_outlook_live["short_percentage"])
            retail_timestamp_utc = str(
                retail_outlook_live.get("fetched_at_utc", now_utc.isoformat())
            )
            retail_source = "myfxbook_live"
        elif historical_rows and historical_rows[0].retail_long_pct is not None:
            latest = historical_rows[0]
            retail_long_pct = float(latest.retail_long_pct)
            retail_short_pct = float(latest.retail_short_pct or (Decimal("100") - latest.retail_long_pct))
            retail_timestamp_utc = latest.data_timestamp_utc.isoformat()
            retail_source = "myfxbook_stored"

        retail_shift_info: dict[str, Any] | None = None
        if retail_long_pct is not None and historical_rows:
            baseline_row = (
                historical_rows[1]
                if (retail_source == "myfxbook_stored" and len(historical_rows) > 1)
                else (historical_rows[0] if retail_source == "myfxbook_live" else None)
            )
            if baseline_row is not None and baseline_row.retail_long_pct is not None:
                delta_long = round(retail_long_pct - float(baseline_row.retail_long_pct), 2)
                retail_shift_info = {
                    "previous_long_pct": float(baseline_row.retail_long_pct),
                    "current_long_pct": retail_long_pct,
                    "long_pct_change": delta_long,
                    "previous_timestamp_utc": baseline_row.data_timestamp_utc.isoformat(),
                }

        retail_contrarian_score: float | None = None
        if retail_long_pct is not None and retail_short_pct is not None:
            imbalance = retail_short_pct - retail_long_pct
            retail_contrarian_score = round(max(-100.0, min(100.0, imbalance * 1.5)), 2)

        news_stmt = (
            select(NewsArticle)
            .where(NewsArticle.published_at_utc >= cutoff_utc)
            .order_by(NewsArticle.published_at_utc.desc())
            .limit(40)
        )
        articles = db.execute(news_stmt).scalars().all()

        base_news_scores: list[float] = []
        quote_news_scores: list[float] = []
        analyzed_headlines: list[dict[str, Any]] = []

        for art in articles:
            currencies = art.currencies_mentioned or []
            if base_ccy not in currencies and quote_ccy not in currencies:
                continue
            combined_text = f"{art.headline}. {art.summary or ''}"
            art_score = score_financial_text(combined_text)
            if base_ccy in currencies:
                base_news_scores.append(art_score)
            if quote_ccy in currencies:
                quote_news_scores.append(art_score)
            analyzed_headlines.append(
                {
                    "headline": art.headline,
                    "source": art.source,
                    "currencies": currencies,
                    "sentiment_polarity": round(art_score, 2),
                    "published_at_utc": art.published_at_utc.isoformat(),
                }
            )

        news_score: float | None = None
        if base_news_scores or quote_news_scores:
            base_avg = sum(base_news_scores) / len(base_news_scores) if base_news_scores else 0.0
            quote_avg = sum(quote_news_scores) / len(quote_news_scores) if quote_news_scores else 0.0
            news_score = round(max(-100.0, min(100.0, (base_avg - quote_avg) * 100.0)), 2)

        inst_score: float | None = None
        inst_label: str | None = None
        if institutional_bias_override:
            clean_inst = institutional_bias_override.strip().lower()
            inst_map = {
                "strong_bullish": 75.0,
                "bullish": 40.0,
                "neutral": 0.0,
                "bearish": -40.0,
                "strong_bearish": -75.0,
            }
            if clean_inst in inst_map:
                inst_label = clean_inst
                inst_score = inst_map[clean_inst]

        weighted_components: list[tuple[float, float]] = []
        available_sources: list[str] = []
        unavailable_sources: list[str] = []

        if retail_contrarian_score is not None:
            weighted_components.append((retail_contrarian_score, 0.45))
            available_sources.append(retail_source or "retail_positioning")
        else:
            unavailable_sources.append("retail_positioning")

        if news_score is not None:
            weighted_components.append((news_score, 0.35))
            available_sources.append("financial_news")
        else:
            unavailable_sources.append("financial_news")

        if inst_score is not None:
            weighted_components.append((inst_score, 0.50))
            available_sources.append("institutional_positioning")
        else:
            unavailable_sources.append("institutional_positioning")

        if weighted_components:
            total_w = sum(w for _, w in weighted_components)
            composite_score = round(
                sum(val * w for val, w in weighted_components) / total_w,
                2,
            )
        else:
            composite_score = 0.0

        classification = classify_sentiment(composite_score)

        return {
            "symbol": canonical_symbol,
            "analyzed_at_utc": now_utc.isoformat(),
            "classification": classification,
            "score": composite_score,
            "retail_positioning": {
                "available": retail_long_pct is not None,
                "source": retail_source,
                "retail_long_pct": retail_long_pct,
                "retail_short_pct": retail_short_pct,
                "contrarian_score": retail_contrarian_score,
                "data_timestamp_utc": retail_timestamp_utc,
                "historical_shift": retail_shift_info,
            },
            "institutional_positioning": {
                "available": inst_label is not None,
                "classification": inst_label,
                "score": inst_score,
                "note": (
                    "Institutional positioning is tracked separately from retail crowd ratios."
                    if inst_label
                    else "No institutional positioning feed (e.g., COT) supplied for this run."
                ),
            },
            "news_sentiment": {
                "available": news_score is not None,
                "articles_analyzed": len(analyzed_headlines),
                "score": news_score,
                "recent_headlines": analyzed_headlines[:5],
            },
            "data_quality": {
                "available_sources": available_sources,
                "unavailable_sources": unavailable_sources,
                "fabricated_data": False,
            },
        }