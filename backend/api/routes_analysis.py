from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.services.email_alert_service import EmailAlertService
from backend.core.logging_config import setup_logging
from backend.db.models import (
    AnalysisHistory,
    ForexSymbol,
    FundamentalAnalysis,
    SentimentAnalysis,
    TechnicalAnalysis,
    TradingSignal,
)
from backend.db.session import get_db
from backend.engines.fundamental_engine import FundamentalAnalysisEngine
from backend.engines.mtf_and_strength_engine import MultiTimeframeAndStrengthEngine
from backend.engines.sentiment_engine import SentimentAnalysisEngine
from backend.engines.technical_engine import TechnicalAnalysisEngine
from backend.engines.trading_intelligence import TradingIntelligenceEngine
from backend.services.ai_intelligence import GeminiIntelligenceService
from backend.services.calendar_service import EconomicCalendarService
from backend.services.mt5_service import MT5ReadOnlyService
from backend.services.myfxbook_service import MyfxbookService
from backend.services.normalizer import (
    infer_pip_size,
    normalize_symbol,
    normalize_timeframe,
    split_currency_pair,
)

logger = setup_logging()
router = APIRouter(prefix="/api/v1", tags=["Analysis & AI"])


class RunAnalysisRequest(BaseModel):
    symbol: str = Field(..., min_length=6, max_length=32, examples=["EURUSD"])
    timeframe: str = Field(default="H1", min_length=1, max_length=16, examples=["H1"])
    candle_count: int = Field(default=1000, ge=30, le=2000)
    include_mtf: bool = Field(default=True)
    mtf_timeframes: list[str] = Field(default_factory=lambda: ["D1", "H4", "H1", "M15"])
    policy_overrides: dict[str, float] | None = Field(default=None)
    institutional_bias_override: str | None = Field(default=None)
    supplied_candles: list[dict[str, Any]] | None = Field(
        default=None,
        description="Optional pre-fetched OHLC candles; when omitted, live candles are fetched from MT5.",
    )


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=4000)
    symbol: str | None = Field(default=None, max_length=32)
    context_snapshot: dict[str, Any] | None = Field(default=None)


def _get_or_create_symbol(db: Session, canonical_symbol: str, digits: int = 5) -> ForexSymbol:
    row = db.execute(
        select(ForexSymbol).where(ForexSymbol.symbol == canonical_symbol)
    ).scalar_one_or_none()
    if row is not None:
        return row

    base_ccy, quote_ccy = split_currency_pair(canonical_symbol)
    row = ForexSymbol(
        symbol=canonical_symbol,
        base_currency=base_ccy,
        quote_currency=quote_ccy,
        pip_size=infer_pip_size(canonical_symbol, digits=digits),
        digits=digits,
    )
    db.add(row)
    db.flush()
    return row


@router.post("/analysis/run")
def run_full_pair_analysis(
    request: RunAnalysisRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Execute the full multi-pillar Forex analysis pipeline for a currency pair and timeframe,
    synthesize structured AI reasoning, and persist all records to Neon PostgreSQL.
    """
    try:
        canonical_symbol = normalize_symbol(request.symbol)
        canonical_tf = normalize_timeframe(request.timeframe)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    mt5_svc = MT5ReadOnlyService()
    tech_engine = TechnicalAnalysisEngine()
    mtf_engine = MultiTimeframeAndStrengthEngine(tech_engine)
    fund_engine = FundamentalAnalysisEngine()
    sent_engine = SentimentAnalysisEngine()
    cal_svc = EconomicCalendarService()
    ti_engine = TradingIntelligenceEngine(min_trade_confidence=get_settings().min_trade_confidence)
    ai_svc = GeminiIntelligenceService()

    freshness_seconds: float | None = None
    digits = 3 if canonical_symbol.endswith("JPY") else 5

    if request.supplied_candles:
        candles = request.supplied_candles
        candle_source = "supplied_snapshot"
    else:
        mt5_res = mt5_svc.fetch_ohlc_candles(
            canonical_symbol,
            canonical_tf,
            count=request.candle_count,
        )
        if mt5_res.get("status") != "ok":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    f"Unable to retrieve live OHLC candles for {canonical_symbol} ({canonical_tf}): "
                    f"{mt5_res.get('status')}. Ensure MetaTrader 5 terminal is open and logged in."
                ),
            )
        candles = mt5_res["candles"]
        freshness_seconds = mt5_res.get("freshness_seconds")
        candle_source = "mt5"
        mt5_svc.persist_candles_to_db(db, canonical_symbol, canonical_tf, candles, digits=digits)

    try:
        tech_report = tech_engine.analyze(canonical_symbol, canonical_tf, candles)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    mtf_report: dict[str, Any] | None = None
    if request.include_mtf and not request.supplied_candles:
        candles_by_tf: dict[str, list[dict[str, Any]]] = {canonical_tf: candles}
        for raw_tf in request.mtf_timeframes:
            try:
                tf_code = normalize_timeframe(raw_tf)
            except ValueError:
                continue
            if tf_code in candles_by_tf:
                continue
            sub_res = mt5_svc.fetch_ohlc_candles(canonical_symbol, tf_code, count=1000)
            if sub_res.get("status") == "ok" and len(sub_res["candles"]) >= 30:
                candles_by_tf[tf_code] = sub_res["candles"]
        if len(candles_by_tf) > 1:
            mtf_report = mtf_engine.analyze_multi_timeframe(canonical_symbol, candles_by_tf)

    fund_report = fund_engine.analyze_pair(
        db,
        canonical_symbol,
        policy_overrides=request.policy_overrides,
    )

    myfx_svc = MyfxbookService()
    live_outlook_item: dict[str, Any] | None = None
    if myfx_svc.is_configured():
        outlook_res = myfx_svc.fetch_community_outlook(canonical_symbol)
        if outlook_res.get("status") == "ok" and outlook_res["symbols"]:
            live_outlook_item = outlook_res["symbols"][0]
            live_outlook_item["fetched_at_utc"] = outlook_res["fetched_at_utc"].isoformat()

    sent_report = sent_engine.analyze_pair(
        db,
        canonical_symbol,
        retail_outlook_live=live_outlook_item,
        institutional_bias_override=request.institutional_bias_override,
    )
    event_risk = cal_svc.get_pair_event_risks(db, canonical_symbol, lookahead_hours=24)

    decision_packet = ti_engine.evaluate_opportunity(
        symbol=canonical_symbol,
        timeframe=canonical_tf,
        technical=tech_report,
        fundamental=fund_report,
        sentiment=sent_report,
        mtf=mtf_report,
        event_risk=event_risk,
        candle_freshness_seconds=freshness_seconds,
        digits=digits,
    )

    synthesis_packet = ai_svc.synthesize_structured_report(
        decision_packet=decision_packet,
        technical_report=tech_report,
        fundamental_report=fund_report,
        sentiment_report=sent_report,
        mtf_report=mtf_report,
    )

    sym_row = _get_or_create_symbol(db, canonical_symbol, digits=digits)
    now_utc = datetime.now(timezone.utc)
    candle_dt = datetime.fromisoformat(tech_report["candle_timestamp_utc"])

    db.add(
        TechnicalAnalysis(
            symbol_id=sym_row.id,
            timeframe=canonical_tf,
            trend_direction=tech_report["trend_direction"],
            market_structure=tech_report["market_structure"],
            indicators=tech_report["indicators"],
            key_levels=tech_report["key_levels"],
            score=Decimal(str(tech_report["score"])),
            candle_timestamp_utc=candle_dt,
        )
    )

    db.add(
        FundamentalAnalysis(
            symbol_id=sym_row.id,
            base_outlook=fund_report["base_currency"]["outlook"],
            quote_outlook=fund_report["quote_currency"]["outlook"],
            pair_bias=fund_report["pair_bias"],
            score=Decimal(str(fund_report["score"])),
            verified_factors={
                "base": fund_report["base_currency"]["verified_economic_data"],
                "quote": fund_report["quote_currency"]["verified_economic_data"],
            },
            analyst_interpretation=fund_report["analyst_interpretation"],
            data_timestamp_utc=now_utc,
        )
    )

    retail_block = sent_report["retail_positioning"]
    db.add(
        SentimentAnalysis(
            symbol_id=sym_row.id,
            classification=sent_report["classification"],
            retail_long_pct=(
                Decimal(str(retail_block["retail_long_pct"]))
                if retail_block["retail_long_pct"] is not None
                else None
            ),
            retail_short_pct=(
                Decimal(str(retail_block["retail_short_pct"]))
                if retail_block["retail_short_pct"] is not None
                else None
            ),
            institutional_bias=sent_report["institutional_positioning"]["classification"],
            news_sentiment_score=(
                Decimal(str(sent_report["news_sentiment"]["score"]))
                if sent_report["news_sentiment"]["score"] is not None
                else None
            ),
            sources_metadata=sent_report["data_quality"],
            data_timestamp_utc=now_utc,
        )
    )

    tp = decision_packet["trade_plan"]
    signal_row = TradingSignal(
        symbol_id=sym_row.id,
        timeframe=canonical_tf,
        decision=decision_packet["decision"],
        entry_zone_low=Decimal(str(tp["entry_zone_low"])) if tp["entry_zone_low"] is not None else None,
        entry_zone_high=Decimal(str(tp["entry_zone_high"])) if tp["entry_zone_high"] is not None else None,
        stop_loss=Decimal(str(tp["stop_loss"])) if tp["stop_loss"] is not None else None,
        take_profit_1=Decimal(str(tp["take_profit_1"])) if tp["take_profit_1"] is not None else None,
        take_profit_2=Decimal(str(tp["take_profit_2"])) if tp["take_profit_2"] is not None else None,
        risk_reward_ratio=(
            Decimal(str(tp["risk_reward_ratio"])) if tp["risk_reward_ratio"] is not None else None
        ),
        confidence_score=Decimal(str(decision_packet["confidence_assessment"]["score"])),
        invalidation_criteria=tp["invalidation_criteria"],
        rationale_json={
            "pillar_scores": decision_packet["pillar_scores"],
            "no_trade_reasons": decision_packet["no_trade_reasons"],
            "ai_report": synthesis_packet["report"],
        },
        outcome_status="pending",
    )
    db.add(signal_row)
    db.flush()

    full_bundle = {
        "analysis_only": True,
        "symbol": canonical_symbol,
        "timeframe": canonical_tf,
        "candle_source": candle_source,
        "chart_candles": [
            {
                "open_time_utc": c["open_time_utc"].isoformat() if hasattr(c["open_time_utc"], "isoformat") else str(c["open_time_utc"]),
                "open": str(c["open"]),
                "high": str(c["high"]),
                "low": str(c["low"]),
                "close": str(c["close"]),
                "tick_volume": int(c.get("tick_volume", 0)),
            }
            for c in candles[-1000:]
        ],
        "decision": decision_packet,
        "ai_synthesis": synthesis_packet,
        "technical": tech_report,
        "multi_timeframe": mtf_report,
        "fundamental": fund_report,
        "sentiment": sent_report,
        "event_risk": event_risk,
    }

    history_row = AnalysisHistory(
        symbol_id=sym_row.id,
        signal_id=signal_row.id,
        trigger_source="manual_api",
        model_used=synthesis_packet["model_used"],
        full_report_json=full_bundle,
        data_freshness_json={
            "candle_source": candle_source,
        "chart_candles": [
            {
                "open_time_utc": c["open_time_utc"].isoformat() if hasattr(c["open_time_utc"], "isoformat") else str(c["open_time_utc"]),
                "open": str(c["open"]),
                "high": str(c["high"]),
                "low": str(c["low"]),
                "close": str(c["close"]),
                "tick_volume": int(c.get("tick_volume", 0)),
            }
            for c in candles[-1000:]
        ],
            "candle_timestamp_utc": tech_report["candle_timestamp_utc"],
            "candle_freshness_seconds": freshness_seconds,
            "evaluated_at_utc": now_utc.isoformat(),
        },
    )
    db.add(history_row)
    db.commit()

    full_bundle["signal_id"] = signal_row.id
    full_bundle["history_id"] = history_row.id
    return full_bundle


@router.post("/chat")
def chat_with_analyst(
    request: ChatRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Natural-language Forex assistant endpoint backed by Gemini tool calling."""
    ai_svc = GeminiIntelligenceService()
    context = dict(request.context_snapshot or {})
    if request.symbol:
        try:
            context["active_symbol"] = normalize_symbol(request.symbol)
        except ValueError:
            pass

    try:
        return ai_svc.answer_natural_language_query(
            db,
            user_message=request.message,
            context_snapshot=context or None,
        )
    except Exception as exc:
        logger.error("Chat endpoint error: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"AI assistant temporarily unavailable ({exc.__class__.__name__}).",
        ) from exc


@router.get("/analysis/signals")
def list_recent_signals(
    limit: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return recent persisted trading signals for the desktop dashboard & signal log."""
    stmt = (
        select(TradingSignal, ForexSymbol.symbol)
        .join(ForexSymbol, TradingSignal.symbol_id == ForexSymbol.id)
        .order_by(TradingSignal.created_at_utc.desc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    items = [
        {
            "id": sig.id,
            "symbol": sym,
            "timeframe": sig.timeframe,
            "decision": sig.decision,
            "entry_zone_low": str(sig.entry_zone_low) if sig.entry_zone_low is not None else None,
            "entry_zone_high": str(sig.entry_zone_high) if sig.entry_zone_high is not None else None,
            "stop_loss": str(sig.stop_loss) if sig.stop_loss is not None else None,
            "take_profit_1": str(sig.take_profit_1) if sig.take_profit_1 is not None else None,
            "take_profit_2": str(sig.take_profit_2) if sig.take_profit_2 is not None else None,
            "risk_reward_ratio": str(sig.risk_reward_ratio) if sig.risk_reward_ratio is not None else None,
            "confidence_score": str(sig.confidence_score) if sig.confidence_score is not None else None,
            "invalidation_criteria": sig.invalidation_criteria,
            "outcome_status": sig.outcome_status,
            "created_at_utc": sig.created_at_utc.isoformat(),
        }
        for sig, sym in rows
    ]
    return {"count": len(items), "signals": items}

@router.post("/analysis/sync-news")
def sync_financial_news(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch latest FX headlines from public RSS feeds into Neon PostgreSQL."""
    from backend.services.news_ingestion_service import NewsIngestionService

    return NewsIngestionService().sync_rss_feeds(db)

@router.post("/analysis/sync-calendar")
def sync_economic_calendar(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Sync the current week's FX macroeconomic events into Neon PostgreSQL."""
    from backend.services.calendar_sync_service import CalendarSyncService

    return CalendarSyncService().sync_weekly_calendar(db)


@router.post("/analysis/sync-feeds")
def sync_calendar_and_news(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Sync weekly economic calendar events and FX news headlines into Neon PostgreSQL."""
    from backend.services.calendar_sync_service import CalendarSyncService
    from backend.services.news_ingestion_service import NewsIngestionService

    try:
        cal_res = CalendarSyncService().sync_weekly_calendar(db)
    except Exception as exc:
        db.rollback()
        cal_res = {"inserted": 0, "updated": 0, "total_fetched": 0, "error": exc.__class__.__name__}
    news_res = NewsIngestionService().sync_rss_feeds(db)
    return {"calendar": cal_res, "news": news_res}


class WatchlistScanRequest(BaseModel):
    symbols: list[str] = Field(
        default_factory=lambda: ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"],
        min_length=1,
        max_length=16,
    )
    timeframe: str = Field(default="H1", min_length=1, max_length=16)
    candle_count: int = Field(default=1000, ge=30, le=2000)
    include_mtf: bool = Field(default=True)
    mtf_timeframes: list[str] = Field(default_factory=lambda: ["D1", "H4", "H1", "M15"])
    policy_overrides: dict[str, float] | None = Field(default=None)
    institutional_bias_override: str | None = Field(default=None)
    supplied_candles_by_symbol: dict[str, list[dict[str, Any]]] | None = Field(default=None)


@router.post("/analysis/scan")
def scan_watchlist_pairs(
    request: WatchlistScanRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Scan multiple currency pairs/metals in one pass, enforce the >70.0% institutional
    confidence gate on every symbol, and rank opportunities by confidence score.
    """
    try:
        canonical_tf = normalize_timeframe(request.timeframe)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    settings = get_settings()
    mt5_svc = MT5ReadOnlyService()
    tech_engine = TechnicalAnalysisEngine()
    mtf_engine = MultiTimeframeAndStrengthEngine(tech_engine)
    fund_engine = FundamentalAnalysisEngine()
    sent_engine = SentimentAnalysisEngine()
    cal_svc = EconomicCalendarService()
    ti_engine = TradingIntelligenceEngine(min_trade_confidence=settings.min_trade_confidence)

    myfx_svc = MyfxbookService()
    outlook_map: dict[str, dict[str, Any]] = {}
    if myfx_svc.is_configured():
        outlook_res = myfx_svc.fetch_community_outlook()
        if outlook_res.get("status") == "ok":
            fetched_iso = outlook_res["fetched_at_utc"].isoformat()
            for item in outlook_res.get("symbols", []):
                sym_key = item.get("symbol")
                if sym_key:
                    item_copy = dict(item)
                    item_copy["fetched_at_utc"] = fetched_iso
                    outlook_map[sym_key] = item_copy

    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for raw_sym in request.symbols:
        try:
            canonical_symbol = normalize_symbol(raw_sym)
        except ValueError as exc:
            errors.append({"symbol": raw_sym, "error": str(exc)})
            continue

        digits = 3 if canonical_symbol.endswith("JPY") else (2 if canonical_symbol.startswith("XAU") else 5)
        freshness_seconds: float | None = None
        supplied_map = request.supplied_candles_by_symbol or {}

        if canonical_symbol in supplied_map and supplied_map[canonical_symbol]:
            candles = supplied_map[canonical_symbol]
            candle_source = "supplied_snapshot"
        else:
            mt5_res = mt5_svc.fetch_ohlc_candles(
                canonical_symbol,
                canonical_tf,
                count=request.candle_count,
            )
            if mt5_res.get("status") != "ok":
                errors.append({
                    "symbol": canonical_symbol,
                    "error": f"MT5 unavailable ({mt5_res.get('status')})",
                })
                continue
            candles = mt5_res["candles"]
            freshness_seconds = mt5_res.get("freshness_seconds")
            candle_source = "mt5"

        try:
            tech_report = tech_engine.analyze(canonical_symbol, canonical_tf, candles)
        except ValueError as exc:
            errors.append({"symbol": canonical_symbol, "error": str(exc)})
            continue

        mtf_report: dict[str, Any] | None = None
        if request.include_mtf and candle_source == "mt5":
            candles_by_tf: dict[str, list[dict[str, Any]]] = {canonical_tf: candles}
            for raw_tf in request.mtf_timeframes:
                try:
                    tf_code = normalize_timeframe(raw_tf)
                except ValueError:
                    continue
                if tf_code in candles_by_tf:
                    continue
                sub_res = mt5_svc.fetch_ohlc_candles(canonical_symbol, tf_code, count=1000)
                if sub_res.get("status") == "ok" and len(sub_res["candles"]) >= 30:
                    candles_by_tf[tf_code] = sub_res["candles"]
            if len(candles_by_tf) > 1:
                mtf_report = mtf_engine.analyze_multi_timeframe(canonical_symbol, candles_by_tf)

        fund_report = fund_engine.analyze_pair(
            db,
            canonical_symbol,
            policy_overrides=request.policy_overrides,
        )
        sent_report = sent_engine.analyze_pair(
            db,
            canonical_symbol,
            retail_outlook_live=outlook_map.get(canonical_symbol),
            institutional_bias_override=request.institutional_bias_override,
        )
        event_risk = cal_svc.get_pair_event_risks(db, canonical_symbol, lookahead_hours=24)

        decision_packet = ti_engine.evaluate_opportunity(
            symbol=canonical_symbol,
            timeframe=canonical_tf,
            technical=tech_report,
            fundamental=fund_report,
            sentiment=sent_report,
            mtf=mtf_report,
            event_risk=event_risk,
            candle_freshness_seconds=freshness_seconds,
            digits=digits,
        )

        conf_score = float(decision_packet["confidence_assessment"]["score"])
        qualified = (
            decision_packet["decision"] != "NO TRADE"
            and conf_score > settings.min_trade_confidence
        )
        plan = decision_packet["trade_plan"]

        results.append({
            "symbol": canonical_symbol,
            "timeframe": canonical_tf,
            "candle_source": candle_source,
            "decision": decision_packet["decision"],
            "trading_direction": decision_packet["trading_direction"],
            "confidence_score": conf_score,
            "institutional_qualified": qualified,
            "composite_score": decision_packet["composite_score"],
            "pillar_scores": decision_packet["pillar_scores"],
            "entry_zone_low": plan.get("entry_zone_low"),
            "entry_zone_high": plan.get("entry_zone_high"),
            "stop_loss": plan.get("stop_loss"),
            "take_profit_1": plan.get("take_profit_1"),
            "risk_reward_ratio": plan.get("risk_reward_ratio"),
            "no_trade_reasons": decision_packet["no_trade_reasons"],
        })

    results.sort(key=lambda r: (r["institutional_qualified"], r["confidence_score"]), reverse=True)
    qualified_count = sum(1 for r in results if r["institutional_qualified"])

    qualified_items = [r for r in results if r["institutional_qualified"]]
    email_alert = EmailAlertService(settings).send_watchlist_alert(canonical_tf, qualified_items)

    return {
        "analysis_only": True,
        "timeframe": canonical_tf,
        "min_trade_confidence": settings.min_trade_confidence,
        "email_alert": email_alert,
        "scanned_count": len(results),
        "qualified_count": qualified_count,
        "results": results,
        "errors": errors,
    }


ALLOWED_OUTCOME_STATUSES = {"pending", "win", "loss", "breakeven", "expired", "skipped"}


class UpdateSignalOutcomeRequest(BaseModel):
    outcome_status: str = Field(..., min_length=3, max_length=24, examples=["win"])


@router.patch("/analysis/signals/{signal_id}/outcome")
def update_signal_outcome(
    signal_id: int,
    request: UpdateSignalOutcomeRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update the realized outcome status of a persisted TradingSignal."""
    normalized = request.outcome_status.strip().lower()
    if normalized not in ALLOWED_OUTCOME_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid outcome_status '{request.outcome_status}'. Allowed: {sorted(ALLOWED_OUTCOME_STATUSES)}",
        )

    sig = db.execute(
        select(TradingSignal).where(TradingSignal.id == signal_id)
    ).scalar_one_or_none()
    if sig is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"TradingSignal id={signal_id} not found.",
        )

    sig.outcome_status = normalized
    db.commit()
    db.refresh(sig)

    return {
        "id": sig.id,
        "timeframe": sig.timeframe,
        "decision": sig.decision,
        "outcome_status": sig.outcome_status,
        "risk_reward_ratio": str(sig.risk_reward_ratio) if sig.risk_reward_ratio is not None else None,
        "confidence_score": str(sig.confidence_score) if sig.confidence_score is not None else None,
    }


@router.get("/analysis/performance")
def get_signal_performance_summary(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute deterministic win rate, net R-multiple, expectancy, and average R:R across persisted signals."""
    rows = db.execute(select(TradingSignal)).scalars().all()

    total_signals = len(rows)
    actionable = [r for r in rows if r.decision != "NO TRADE"]
    wins = [r for r in actionable if (r.outcome_status or "").lower() == "win"]
    losses = [r for r in actionable if (r.outcome_status or "").lower() == "loss"]
    breakevens = [r for r in actionable if (r.outcome_status or "").lower() == "breakeven"]
    pending = [r for r in actionable if (r.outcome_status or "pending").lower() == "pending"]
    expired = [r for r in actionable if (r.outcome_status or "").lower() == "expired"]
    skipped = [r for r in actionable if (r.outcome_status or "").lower() == "skipped"]

    closed_count = len(wins) + len(losses) + len(breakevens)
    win_rate_pct = round((len(wins) / closed_count) * 100.0, 2) if closed_count > 0 else 0.0

    net_r = 0.0
    for w in wins:
        net_r += float(w.risk_reward_ratio) if w.risk_reward_ratio is not None else 1.0
    net_r -= float(len(losses))
    net_r = round(net_r, 2)

    expectancy_r = round(net_r / closed_count, 2) if closed_count > 0 else 0.0

    rr_vals = [float(r.risk_reward_ratio) for r in actionable if r.risk_reward_ratio is not None]
    avg_rr = round(sum(rr_vals) / len(rr_vals), 2) if rr_vals else 0.0

    return {
        "total_signals": total_signals,
        "actionable_signals": len(actionable),
        "closed_trades": closed_count,
        "wins": len(wins),
        "losses": len(losses),
        "breakevens": len(breakevens),
        "pending": len(pending),
        "expired": len(expired),
        "skipped": len(skipped),
        "win_rate_pct": win_rate_pct,
        "net_r_multiple": net_r,
        "expectancy_r": expectancy_r,
        "avg_risk_reward": avg_rr,
    }


class PositionSizeRequest(BaseModel):
    symbol: str = Field(..., min_length=3, max_length=20, examples=["EURUSD"])
    account_balance: float = Field(..., gt=0, examples=[10000.0])
    risk_percent: float = Field(default=1.0, ge=0.05, le=10.0, examples=[1.0])
    entry_price: float = Field(..., gt=0, examples=[1.0850])
    stop_loss: float = Field(..., gt=0, examples=[1.0810])
    take_profit: float | None = Field(default=None, gt=0, examples=[1.0930])


@router.post("/analysis/position-size")
def compute_position_size(request: PositionSizeRequest) -> dict[str, Any]:
    """Deterministically calculate institutional lot size, pip risk, and projected reward."""
    from backend.engines.risk_calculator import calculate_position_size

    try:
        return calculate_position_size(
            symbol=request.symbol,
            account_balance=request.account_balance,
            risk_percent=request.risk_percent,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.get("/analysis/alerts/status")
def get_email_alert_status() -> dict[str, Any]:
    """Return non-secret SMTP email alert configuration status."""
    return EmailAlertService(get_settings()).get_status()


@router.post("/analysis/alerts/test")
def send_test_email_alert() -> dict[str, Any]:
    """Send a test email alert to verify SMTP settings."""
    result = EmailAlertService(get_settings()).send_test_alert()
    if result.get("status") == "error":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=result.get("detail", "SMTP delivery error."),
        )
    return result
