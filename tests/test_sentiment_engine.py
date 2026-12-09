from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete

from backend.db.models import ForexSymbol, NewsArticle, SentimentAnalysis
from backend.db.session import get_session_factory
from backend.engines.sentiment_engine import SentimentAnalysisEngine


def test_sentiment_engine_no_fabrication_when_unavailable():
    engine = SentimentAnalysisEngine()
    session_local = get_session_factory()
    with session_local() as db:
        result = engine.analyze_pair(db, "NZDCHF")
        assert result["classification"] == "neutral"
        assert result["score"] == 0.0
        assert result["data_quality"]["fabricated_data"] is False
        assert "retail_positioning" in result["data_quality"]["unavailable_sources"]
        assert "institutional_positioning" in result["data_quality"]["unavailable_sources"]


def test_sentiment_engine_retail_contrarian_shift_and_news():
    engine = SentimentAnalysisEngine()
    now_utc = datetime.now(timezone.utc)
    session_local = get_session_factory()

    with session_local() as db:
        sym = ForexSymbol(
            symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            pip_size=Decimal("0.010000"),
            digits=2,
        )
        db.add(sym)
        db.flush()

        try:
            db.add(
                SentimentAnalysis(
                    symbol_id=sym.id,
                    classification="neutral",
                    retail_long_pct=Decimal("45.00"),
                    retail_short_pct=Decimal("55.00"),
                    sources_metadata={"provider": "test"},
                    data_timestamp_utc=now_utc - timedelta(hours=6),
                )
            )
            db.add(
                NewsArticle(
                    source="test_wire",
                    url_hash="test_hash_xau_1",
                    url="https://example.com/news/1",
                    headline="Gold surges as Fed signals dovish rate cut expectations",
                    summary="Strong demand after weak US payrolls.",
                    currencies_mentioned=["XAU", "USD"],
                    published_at_utc=now_utc - timedelta(hours=1),
                )
            )
            db.commit()

            report = engine.analyze_pair(
                db,
                "XAUUSD",
                retail_outlook_live={
                    "long_percentage": 28.0,
                    "short_percentage": 72.0,
                    "fetched_at_utc": now_utc.isoformat(),
                },
                reference_utc=now_utc,
            )

            assert report["classification"] in ("bullish", "strong_bullish")
            assert report["score"] > 20.0
            assert report["retail_positioning"]["historical_shift"]["long_pct_change"] == -17.0
            assert report["institutional_positioning"]["available"] is False
            assert report["news_sentiment"]["articles_analyzed"] == 1
        finally:
            db.execute(delete(NewsArticle).where(NewsArticle.source == "test_wire"))
            db.execute(delete(SentimentAnalysis).where(SentimentAnalysis.symbol_id == sym.id))
            db.execute(delete(ForexSymbol).where(ForexSymbol.id == sym.id))
            db.commit()