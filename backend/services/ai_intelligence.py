import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, cast

from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging
from backend.engines.fundamental_engine import FundamentalAnalysisEngine
from backend.engines.sentiment_engine import SentimentAnalysisEngine
from backend.engines.technical_engine import TechnicalAnalysisEngine
from backend.services.calendar_service import EconomicCalendarService
from backend.services.gemini_client import TRANSIENT_HTTP_CODES, get_gemini_client
from backend.services.mt5_service import MT5ReadOnlyService
from backend.services.normalizer import normalize_symbol, normalize_timeframe

logger = setup_logging()

FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.8-flash")

SYSTEM_GUARDRAIL_PROMPT = """You are the Senior Quantitative Forex AI Analyst inside an ANALYSIS-ONLY desktop application.
STRICT RULES:
1. NEVER recommend or imply automatic trade execution. Always treat the user as the sole human decision-maker.
2. NEVER invent, estimate, or hallucinate prices, candle values, technical indicators, economic releases, account balances, or positioning ratios.
3. Rely EXCLUSIVELY on the verified Python engine outputs and tool call results provided to you.
4. Always cite the data timestamps and explicitly flag missing, stale, or conflicting signals.
5. Distinguish retail crowd positioning from institutional positioning, and verified economic releases from analyst interpretation."""


class StructuredTradingReport(BaseModel):
    """Pydantic-validated JSON output schema returned by Gemini synthesis."""

    symbol: str
    timeframe: str
    decision: str
    executive_summary: str = Field(..., min_length=10)
    fundamental_explanation: str = Field(..., min_length=10)
    technical_explanation: str = Field(..., min_length=10)
    sentiment_explanation: str = Field(..., min_length=10)
    conflicting_signals: list[str] = Field(default_factory=list)
    upcoming_risk_warnings: list[str] = Field(default_factory=list)
    trade_plan_rationale: str = Field(..., min_length=10)
    data_freshness_summary: str = Field(..., min_length=5)


class GeminiIntelligenceService:
    """Central Gemini AI reasoning, structured report synthesis, and tool-calling chat service."""

    def __init__(self, max_retries: int = 3) -> None:
        self.settings = get_settings()
        self.max_retries = max_retries

    def _candidate_models(self) -> list[str]:
        primary = self.settings.gemini_model.strip()
        models = [primary] if primary else []
        for m in FALLBACK_MODELS:
            if m not in models:
                models.append(m)
        return models

    def _generate_with_retry(
        self,
        contents: Any,
        config: types.GenerateContentConfig,
    ) -> Any:
        client = get_gemini_client()
        last_exc: Exception | None = None

        for model_name in self._candidate_models():
            for attempt in range(1, self.max_retries + 1):
                try:
                    return client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                except genai_errors.APIError as exc:
                    last_exc = exc
                    if exc.code == 404:
                        logger.warning(
                            "Gemini model '%s' returned 404; trying next fallback model...",
                            model_name,
                        )
                        break
                    if exc.code in TRANSIENT_HTTP_CODES and attempt < self.max_retries:
                        backoff = 2 ** (attempt - 1)
                        logger.warning(
                            "Gemini transient APIError (code=%s) attempt %d/%d; retrying in %ds...",
                            exc.code,
                            attempt,
                            self.max_retries,
                            backoff,
                        )
                        time.sleep(backoff)
                        continue
                    raise
        if last_exc:
            raise last_exc

    def synthesize_structured_report(
        self,
        decision_packet: dict[str, Any],
        technical_report: dict[str, Any],
        fundamental_report: dict[str, Any],
        sentiment_report: dict[str, Any],
        mtf_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Synthesize independent Python engine outputs into a validated StructuredTradingReport.
        Falls back gracefully to deterministic summaries if Gemini is unavailable.
        """
        symbol = decision_packet["symbol"]
        timeframe = decision_packet["analysis_timeframe"]
        decision = decision_packet["decision"]

        verified_context = {
            "trading_decision": decision_packet,
            "technical_summary": {
                "trend_direction": technical_report.get("trend_direction"),
                "score": technical_report.get("score"),
                "candle_timestamp_utc": technical_report.get("candle_timestamp_utc"),
                "structure_bias": technical_report.get("market_structure", {}).get("structure_bias"),
                "bos_events": technical_report.get("market_structure", {}).get("bos_events", []),
                "choch_events": technical_report.get("market_structure", {}).get("choch_events", []),
                "smart_money_concepts": technical_report.get("smart_money_concepts", {}),
                "candlestick_patterns": technical_report.get("candlestick_patterns", []),
                "indicators": technical_report.get("indicators", {}),
                "key_levels": technical_report.get("key_levels", {}),
            },
            "mtf_summary": (
                {
                    "overall_mtf_bias": mtf_report.get("overall_mtf_bias"),
                    "composite_mtf_score": mtf_report.get("composite_mtf_score"),
                    "mtf_agreement_pct": mtf_report.get("mtf_agreement_pct"),
                    "conflicts": mtf_report.get("conflicts", []),
                }
                if mtf_report
                else None
            ),
            "fundamental_summary": fundamental_report,
            "sentiment_summary": sentiment_report,
        }

        prompt = (
            f"Analyze the following verified quantitative Forex intelligence packet for {symbol} ({timeframe}).\n"
            f"Preserve the exact decision ('{decision}') and exact numeric levels from 'trading_decision'.\n"
            f"Explain the fundamental, technical, and sentiment drivers, highlight any conflicting signals or "
            f"economic event risks, and summarize data freshness timestamps.\n\n"
            f"VERIFIED_DATA_JSON:\n{json.dumps(verified_context, default=str)}"
        )

        try:
            response = self._generate_with_retry(
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_GUARDRAIL_PROMPT,
                    temperature=0.1,
                    response_mime_type="application/json",
                    response_schema=StructuredTradingReport,
                ),
            )
            parsed = cast(StructuredTradingReport | None, response.parsed)
            if parsed is None:
                raise ValueError("Gemini returned empty parsed response for StructuredTradingReport.")

            report_dict = parsed.model_dump()
            report_dict["symbol"] = symbol
            report_dict["timeframe"] = timeframe
            report_dict["decision"] = decision

            return {
                "ai_synthesized": True,
                "model_used": self.settings.gemini_model,
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "report": report_dict,
            }
        except Exception as exc:
            logger.warning(
                "Falling back to deterministic report synthesis due to Gemini error: %s (%s)",
                exc.__class__.__name__,
                getattr(exc, "message", str(exc)),
            )
            fallback = StructuredTradingReport(
                symbol=symbol,
                timeframe=timeframe,
                decision=decision,
                executive_summary=(
                    f"{symbol} ({timeframe}) evaluated as {decision} "
                    f"(composite score {decision_packet.get('composite_score')})."
                ),
                fundamental_explanation=fundamental_report.get(
                    "analyst_interpretation",
                    "Fundamental evaluation completed from verified calendar records.",
                ),
                technical_explanation=(
                    f"Technical trend is {technical_report.get('trend_direction')} "
                    f"(score {technical_report.get('score')}) with structure bias "
                    f"{technical_report.get('market_structure', {}).get('structure_bias')}."
                ),
                sentiment_explanation=(
                    f"Sentiment classified as {sentiment_report.get('classification')} "
                    f"(score {sentiment_report.get('score')})."
                ),
                conflicting_signals=(
                    (mtf_report.get("conflicts", []) if mtf_report else [])
                    + decision_packet.get("no_trade_reasons", [])
                ),
                upcoming_risk_warnings=[
                    f"{ev.get('currency')} {ev.get('title')} ({ev.get('impact')}) at {ev.get('scheduled_at_utc')}"
                    for ev in decision_packet.get("upcoming_economic_risks", [])
                ],
                trade_plan_rationale=decision_packet.get("trade_plan", {}).get(
                    "invalidation_criteria", "See deterministic trade plan levels."
                ),
                data_freshness_summary=(
                    f"Candles: {technical_report.get('candle_timestamp_utc')} | "
                    f"Evaluated: {decision_packet.get('evaluated_at_utc')}"
                ),
            )
            return {
                "ai_synthesized": False,
                "fallback_reason": f"{exc.__class__.__name__}: {getattr(exc, 'message', str(exc))}",
                "model_used": self.settings.gemini_model,
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "report": fallback.model_dump(),
            }

    def build_analysis_tools(self, db: Session) -> list[Callable[..., dict[str, Any]]]:
        """Construct read-only Python tool callables bound to the current DB session."""
        mt5_svc = MT5ReadOnlyService()
        tech_engine = TechnicalAnalysisEngine()
        fund_engine = FundamentalAnalysisEngine()
        sent_engine = SentimentAnalysisEngine()
        cal_svc = EconomicCalendarService()

        def get_live_pair_quote(symbol: str) -> dict[str, Any]:
            """Fetch live bid/ask quote and freshness timestamp from MetaTrader 5 for a Forex pair (e.g. EURUSD)."""
            clean_sym = normalize_symbol(symbol)
            return json.loads(json.dumps(mt5_svc.fetch_live_tick(clean_sym), default=str))

        def run_technical_analysis_tool(symbol: str, timeframe: str) -> dict[str, Any]:
            """Run deterministic Python technical analysis on live MT5 OHLC candles for a symbol and timeframe (e.g. H1)."""
            clean_sym = normalize_symbol(symbol)
            clean_tf = normalize_timeframe(timeframe)
            candle_res = mt5_svc.fetch_ohlc_candles(clean_sym, clean_tf, count=1000)
            if candle_res.get("status") != "ok":
                return {
                    "status": candle_res.get("status", "unavailable"),
                    "symbol": clean_sym,
                    "timeframe": clean_tf,
                    "detail": "Live MT5 OHLC candles unavailable; do not fabricate technical indicators.",
                }
            analysis = tech_engine.analyze(clean_sym, clean_tf, candle_res["candles"])
            return json.loads(json.dumps(analysis, default=str))

        def get_fundamental_outlook_tool(symbol: str) -> dict[str, Any]:
            """Analyze central bank policies and verified macroeconomic releases for a Forex pair."""
            clean_sym = normalize_symbol(symbol)
            return json.loads(json.dumps(fund_engine.analyze_pair(db, clean_sym), default=str))

        def get_sentiment_outlook_tool(symbol: str) -> dict[str, Any]:
            """Analyze retail positioning, news sentiment, and available institutional bias for a Forex pair."""
            clean_sym = normalize_symbol(symbol)
            return json.loads(json.dumps(sent_engine.analyze_pair(db, clean_sym), default=str))

        def get_economic_event_risks_tool(symbol: str) -> dict[str, Any]:
            """Check upcoming 24h high- and medium-impact economic calendar events affecting a Forex pair."""
            clean_sym = normalize_symbol(symbol)
            return json.loads(
                json.dumps(
                    cal_svc.get_pair_event_risks(db, clean_sym, lookahead_hours=24),
                    default=str,
                )
            )

        return [
            get_live_pair_quote,
            run_technical_analysis_tool,
            get_fundamental_outlook_tool,
            get_sentiment_outlook_tool,
            get_economic_event_risks_tool,
        ]

    def answer_natural_language_query(
        self,
        db: Session,
        user_message: str,
        context_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Answer a natural-language Forex question using Gemini tool calling over verified Python tools."""
        tools = self.build_analysis_tools(db)
        contents = user_message.strip()
        if context_snapshot:
            contents = (
                f"ACTIVE_ANALYSIS_CONTEXT:\n{json.dumps(context_snapshot, default=str)}\n\n"
                f"USER_QUESTION:\n{contents}"
            )

        try:
            response = self._generate_with_retry(
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_GUARDRAIL_PROMPT,
                    temperature=0.2,
                    tools=tools,
                ),
            )
            return {
                "status": "ok",
                "analysis_only": True,
                "model_used": self.settings.gemini_model,
                "answered_at_utc": datetime.now(timezone.utc).isoformat(),
                "answer": response.text or "No response generated.",
            }
        except Exception as exc:
            err_code = getattr(exc, "code", "n/a")
            err_detail = f"{exc.__class__.__name__} (code={err_code})"
            logger.error("Gemini chat generation error: %s - %s", err_detail, getattr(exc, "message", str(exc)))

            ctx = context_snapshot or {}
            active_sym = ctx.get("symbol") or ctx.get("active_symbol") or "EURUSD"
            active_tf = ctx.get("timeframe") or "M15"
            fund_data = FundamentalAnalysisEngine().analyze_pair(db, active_sym)
            sent_data = SentimentAnalysisEngine().analyze_pair(db, active_sym)

            lines = [
                f"[Deterministic Analysis Mode - Gemini Quota/Offline ({err_detail})]",
                f"* Active Pair & Timeframe: {active_sym} ({active_tf})",
            ]

            decision = ctx.get("decision") or {}
            if decision:
                tp = decision.get("trade_plan") or {}
                lines.append(
                    f"* Decision: {decision.get('decision')} (Composite Score: {decision.get('composite_score')})"
                )
                if tp.get("entry_zone_low") is not None:
                    lines.append(
                        f"* Trade Plan: Entry {tp.get('entry_zone_low')} - {tp.get('entry_zone_high')} | "
                        f"SL {tp.get('stop_loss')} | TP1 {tp.get('take_profit_1')} | TP2 {tp.get('take_profit_2')} | "
                        f"R:R 1:{tp.get('risk_reward_ratio')}"
                    )

            tech = ctx.get("technical") or {}
            if tech:
                ind = tech.get("indicators") or {}
                ms = tech.get("market_structure") or {}
                lines.append(
                    f"* Technical Analysis: Trend={tech.get('trend_direction')} (Score: {tech.get('score')}), "
                    f"Structure={ms.get('structure_bias')}, Close={ind.get('last_close')}, "
                    f"EMA20={ind.get('ema_20')}, EMA50={ind.get('ema_50')}, RSI14={ind.get('rsi_14')}, ATR14={ind.get('atr_14')}"
                )
            else:
                lines.append(
                    "* Technical Analysis: Click 'Run Live Analysis (MT5)' first so active indicators are loaded into chat context."
                )

            lines.append(
                f"* Fundamental Outlook: {fund_data['pair_bias']} (Score: {fund_data['score']}) - {fund_data['analyst_interpretation']}"
            )
            lines.append(
                f"* Sentiment Outlook: {sent_data['classification']} (Score: {sent_data['score']})"
            )

            return {
                "status": "fallback",
                "analysis_only": True,
                "model_used": self.settings.gemini_model,
                "answered_at_utc": datetime.now(timezone.utc).isoformat(),
                "answer": "\n".join(lines),
            }
