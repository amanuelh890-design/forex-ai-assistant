from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.session import Base


class UTCDateTime(TypeDecorator[datetime]):
    """Ensures all datetimes stored in and retrieved from PostgreSQL are UTC-aware."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    settings: Mapped[list["AppSetting"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    trading_accounts: Mapped[list["TradingAccount"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class AppSetting(Base):
    __tablename__ = "app_settings"
    __table_args__ = (UniqueConstraint("user_id", "setting_key", name="uq_user_setting_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    setting_key: Mapped[str] = mapped_column(String(100), nullable=False)
    setting_value: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    updated_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)

    user: Mapped["User"] = relationship(back_populates="settings")


class ForexSymbol(Base):
    __tablename__ = "forex_symbols"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    base_currency: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    pip_size: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=Decimal("0.000100"))
    digits: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class MarketPrice(Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        Index("ix_market_prices_symbol_time", "symbol_id", "quoted_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    bid: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    ask: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    spread_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quoted_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    ingested_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class HistoricalCandle(Base):
    __tablename__ = "historical_candles"
    __table_args__ = (
        UniqueConstraint("symbol_id", "timeframe", "open_time_utc", name="uq_candle_symbol_tf_time"),
        Index("ix_candles_symbol_tf_time", "symbol_id", "timeframe", "open_time_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    open_time_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    open_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    high_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    low_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    close_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    tick_volume: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="mt5")


class EconomicEvent(Base):
    __tablename__ = "economic_events"
    __table_args__ = (
        UniqueConstraint("source", "external_event_id", name="uq_economic_event_source_ext_id"),
        Index("ix_economic_events_currency_time", "currency", "scheduled_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    external_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    impact: Mapped[str] = mapped_column(String(16), nullable=False)
    scheduled_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    actual_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    forecast_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)


class NewsArticle(Base):
    __tablename__ = "news_articles"
    __table_args__ = (
        UniqueConstraint("source", "url_hash", name="uq_news_source_url_hash"),
        Index("ix_news_published_at", "published_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    currencies_mentioned: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    published_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    ingested_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class FundamentalAnalysis(Base):
    __tablename__ = "fundamental_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False, index=True)
    base_outlook: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_outlook: Mapped[str] = mapped_column(String(32), nullable=False)
    pair_bias: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    verified_factors: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    analyst_interpretation: Mapped[str] = mapped_column(Text, nullable=False)
    data_timestamp_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class TechnicalAnalysis(Base):
    __tablename__ = "technical_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    trend_direction: Mapped[str] = mapped_column(String(24), nullable=False)
    market_structure: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    indicators: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    key_levels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    candle_timestamp_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class SentimentAnalysis(Base):
    __tablename__ = "sentiment_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False, index=True)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    retail_long_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    retail_short_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    institutional_bias: Mapped[str | None] = mapped_column(String(32), nullable=True)
    news_sentiment_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    sources_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    data_timestamp_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class TradingSignal(Base):
    __tablename__ = "trading_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(10), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    entry_zone_low: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    entry_zone_high: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    take_profit_1: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    take_profit_2: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    risk_reward_ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    invalidation_criteria: Mapped[str] = mapped_column(Text, nullable=False)
    rationale_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    outcome_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class AnalysisHistory(Base):
    __tablename__ = "analysis_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("forex_symbols.id", ondelete="CASCADE"), nullable=False, index=True)
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("trading_signals.id", ondelete="SET NULL"), nullable=True)
    trigger_source: Mapped[str] = mapped_column(String(40), nullable=False)
    model_used: Mapped[str] = mapped_column(String(64), nullable=False)
    full_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    data_freshness_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class TradingAccount(Base):
    __tablename__ = "trading_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    account_identifier: Mapped[str] = mapped_column(String(64), nullable=False)
    broker_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    account_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    equity: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    is_read_only: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    synced_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    user: Mapped["User"] = relationship(back_populates="trading_accounts")


class PerformanceStatistic(Base):
    __tablename__ = "performance_statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("trading_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(32), nullable=False)
    total_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    win_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    profit_factor: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    max_drawdown_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    net_profit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    recorded_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)


class IntegrationConfiguration(Base):
    __tablename__ = "integration_configurations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    endpoint_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credential_env_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    last_health_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unconfigured")
    updated_at_utc: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now, nullable=False)