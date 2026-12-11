from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import MetaTrader5 as mt5
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.core.logging_config import setup_logging
from backend.db.models import ForexSymbol, HistoricalCandle, MarketPrice
from backend.services.normalizer import (
    TimeframeCode,
    compute_freshness_seconds,
    epoch_to_utc,
    infer_pip_size,
    normalize_symbol,
    normalize_timeframe,
    split_currency_pair,
)

logger = setup_logging()

MT5_TIMEFRAME_MAP: dict[TimeframeCode, int] = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
    "W1": mt5.TIMEFRAME_W1,
    "MN1": mt5.TIMEFRAME_MN1,
}


class MT5ReadOnlyService:
    """Read-only MetaTrader 5 integration service for market data and account telemetry."""

    def _ensure_initialized(self) -> bool:
        """Initialize IPC connection to the local Windows MT5 terminal."""
        if mt5.initialize():
            return True
        err = mt5.last_error()
        logger.warning("MT5 terminal initialization failed: %s", err)
        return False

    def resolve_broker_symbol(self, canonical_symbol: str) -> str | None:
        """
        Match canonical symbol (e.g., 'EURUSD') against broker-suffixed symbols
        (e.g., 'EURUSD', 'EURUSDm', 'EURUSD.raw') in Market Watch.
        """
        norm = normalize_symbol(canonical_symbol)
        if mt5.symbol_select(norm, True):
            return norm

        matches = mt5.symbols_get(group=f"*{norm}*")
        if not matches:
            return None
        for info in matches:
            if info.name.upper().startswith(norm):
                if mt5.symbol_select(info.name, True):
                    return info.name
        return None

    def get_status(self) -> dict[str, Any]:
        """Return MT5 terminal connection and read-only safety diagnostics."""
        if not self._ensure_initialized():
            return {
                "status": "terminal_unavailable",
                "read_only": True,
                "order_execution_enabled": False,
                "detail": "MetaTrader 5 desktop terminal is not running or not logged in.",
            }

        term = mt5.terminal_info()
        acct = mt5.account_info()
        return {
            "status": "connected",
            "read_only": True,
            "order_execution_enabled": False,
            "terminal_company": getattr(term, "company", None),
            "terminal_connected": bool(getattr(term, "connected", False)),
            "account_login": getattr(acct, "login", None),
            "account_server": getattr(acct, "server", None),
            "account_currency": getattr(acct, "currency", None),
        }

    def fetch_live_tick(self, symbol: str) -> dict[str, Any]:
        """Fetch latest bid/ask quote and freshness metadata from MT5."""
        canonical = normalize_symbol(symbol)
        if not self._ensure_initialized():
            return {"status": "terminal_unavailable", "symbol": canonical}

        broker_sym = self.resolve_broker_symbol(canonical)
        if not broker_sym:
            return {
                "status": "symbol_not_found",
                "symbol": canonical,
                "detail": f"Symbol {canonical} not available in MT5 Market Watch.",
            }

        tick = mt5.symbol_info_tick(broker_sym)
        sym_info = mt5.symbol_info(broker_sym)
        if tick is None:
            return {"status": "no_tick_data", "symbol": canonical}

        quoted_utc = epoch_to_utc(tick.time)
        return {
            "status": "ok",
            "source": "mt5",
            "symbol": canonical,
            "broker_symbol": broker_sym,
            "bid": Decimal(str(tick.bid)),
            "ask": Decimal(str(tick.ask)),
            "spread_points": getattr(sym_info, "spread", None),
            "digits": getattr(sym_info, "digits", 5),
            "quoted_at_utc": quoted_utc,
            "freshness_seconds": compute_freshness_seconds(quoted_utc),
        }

    def fetch_ohlc_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int = 1000,
    ) -> dict[str, Any]:
        """Retrieve historical OHLC candles from MT5 for the specified timeframe."""
        canonical = normalize_symbol(symbol)
        tf_code = normalize_timeframe(timeframe)
        bounded_count = max(1, min(count, 5000))

        if not self._ensure_initialized():
            return {
                "status": "terminal_unavailable",
                "symbol": canonical,
                "timeframe": tf_code,
                "candles": [],
            }

        broker_sym = self.resolve_broker_symbol(canonical)
        if not broker_sym:
            return {
                "status": "symbol_not_found",
                "symbol": canonical,
                "timeframe": tf_code,
                "candles": [],
            }

        mt5_tf = MT5_TIMEFRAME_MAP[tf_code]
        rates = mt5.copy_rates_from_pos(broker_sym, mt5_tf, 0, bounded_count)
        if rates is None or len(rates) == 0:
            return {
                "status": "no_candle_data",
                "symbol": canonical,
                "timeframe": tf_code,
                "candles": [],
            }

        candles: list[dict[str, Any]] = []
        for bar in rates:
            candles.append(
                {
                    "open_time_utc": epoch_to_utc(int(bar["time"])),
                    "open": Decimal(str(bar["open"])),
                    "high": Decimal(str(bar["high"])),
                    "low": Decimal(str(bar["low"])),
                    "close": Decimal(str(bar["close"])),
                    "tick_volume": int(bar["tick_volume"]),
                }
            )

        latest_time = candles[-1]["open_time_utc"]
        return {
            "status": "ok",
            "source": "mt5",
            "symbol": canonical,
            "broker_symbol": broker_sym,
            "timeframe": tf_code,
            "count": len(candles),
            "latest_candle_utc": latest_time,
            "freshness_seconds": compute_freshness_seconds(latest_time),
            "candles": candles,
        }

    def fetch_account_summary(self) -> dict[str, Any]:
        """Read-only snapshot of MT5 account balance, equity, margin, and leverage."""
        if not self._ensure_initialized():
            return {"status": "terminal_unavailable", "read_only": True}

        acct = mt5.account_info()
        if acct is None:
            return {"status": "account_unavailable", "read_only": True}

        return {
            "status": "ok",
            "read_only": True,
            "login": str(acct.login),
            "broker": acct.company,
            "server": acct.server,
            "currency": acct.currency,
            "balance": Decimal(str(acct.balance)),
            "equity": Decimal(str(acct.equity)),
            "margin": Decimal(str(acct.margin)),
            "free_margin": Decimal(str(acct.margin_free)),
            "leverage": int(acct.leverage),
            "synced_at_utc": datetime.now(timezone.utc),
        }

    def fetch_open_positions(self) -> dict[str, Any]:
        """Read-only list of currently open positions in MT5."""
        if not self._ensure_initialized():
            return {"status": "terminal_unavailable", "positions": []}

        raw_positions = mt5.positions_get()
        if raw_positions is None:
            return {"status": "ok", "count": 0, "positions": []}

        positions = [
            {
                "ticket": int(pos.ticket),
                "symbol": pos.symbol,
                "side": "BUY" if pos.type == 0 else "SELL",
                "volume": float(pos.volume),
                "open_price": Decimal(str(pos.price_open)),
                "current_price": Decimal(str(pos.price_current)),
                "stop_loss": Decimal(str(pos.sl)),
                "take_profit": Decimal(str(pos.tp)),
                "profit": Decimal(str(pos.profit)),
                "opened_at_utc": epoch_to_utc(pos.time),
            }
            for pos in raw_positions
        ]
        return {"status": "ok", "count": len(positions), "positions": positions}

    def fetch_historical_deals(self, days: int = 30) -> dict[str, Any]:
        """Read-only historical closed deals over the past N days."""
        if not self._ensure_initialized():
            return {"status": "terminal_unavailable", "deals": []}

        end_utc = datetime.now(timezone.utc)
        start_utc = end_utc - timedelta(days=max(1, min(days, 365)))
        raw_deals = mt5.history_deals_get(start_utc, end_utc)
        if raw_deals is None:
            return {"status": "ok", "count": 0, "deals": []}

        deals = [
            {
                "ticket": int(deal.ticket),
                "order": int(deal.order),
                "symbol": deal.symbol,
                "volume": float(deal.volume),
                "price": Decimal(str(deal.price)),
                "profit": Decimal(str(deal.profit)),
                "commission": Decimal(str(deal.commission)),
                "swap": Decimal(str(deal.swap)),
                "executed_at_utc": epoch_to_utc(deal.time),
            }
            for deal in raw_deals
            if deal.symbol
        ]
        return {"status": "ok", "count": len(deals), "deals": deals}

    def persist_candles_to_db(
        self,
        db: Session,
        symbol: str,
        timeframe: str,
        candles: list[dict[str, Any]],
        digits: int = 5,
    ) -> int:
        """Upsert normalized OHLC candles into Neon PostgreSQL."""
        if not candles:
            return 0

        canonical = normalize_symbol(symbol)
        tf_code = normalize_timeframe(timeframe)
        base_ccy, quote_ccy = split_currency_pair(canonical)

        sym_row = db.execute(
            select(ForexSymbol).where(ForexSymbol.symbol == canonical)
        ).scalar_one_or_none()

        if sym_row is None:
            sym_row = ForexSymbol(
                symbol=canonical,
                base_currency=base_ccy,
                quote_currency=quote_ccy,
                pip_size=infer_pip_size(canonical, digits=digits),
                digits=digits,
            )
            db.add(sym_row)
            db.flush()

        rows = [
            {
                "symbol_id": sym_row.id,
                "timeframe": tf_code,
                "open_time_utc": c["open_time_utc"],
                "open_price": c["open"],
                "high_price": c["high"],
                "low_price": c["low"],
                "close_price": c["close"],
                "tick_volume": c["tick_volume"],
                "source": "mt5",
            }
            for c in candles
        ]

        stmt = pg_insert(HistoricalCandle).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_candle_symbol_tf_time",
            set_={
                "open_price": stmt.excluded.open_price,
                "high_price": stmt.excluded.high_price,
                "low_price": stmt.excluded.low_price,
                "close_price": stmt.excluded.close_price,
                "tick_volume": stmt.excluded.tick_volume,
            },
        )
        db.execute(stmt)
        db.commit()
        return len(rows)

    def persist_tick_to_db(self, db: Session, tick_payload: dict[str, Any]) -> None:
        """Persist a verified live quote snapshot into market_prices."""
        if tick_payload.get("status") != "ok":
            return

        canonical = normalize_symbol(tick_payload["symbol"])
        base_ccy, quote_ccy = split_currency_pair(canonical)
        digits = int(tick_payload.get("digits", 5))

        sym_row = db.execute(
            select(ForexSymbol).where(ForexSymbol.symbol == canonical)
        ).scalar_one_or_none()

        if sym_row is None:
            sym_row = ForexSymbol(
                symbol=canonical,
                base_currency=base_ccy,
                quote_currency=quote_ccy,
                pip_size=infer_pip_size(canonical, digits=digits),
                digits=digits,
            )
            db.add(sym_row)
            db.flush()

        db.add(
            MarketPrice(
                symbol_id=sym_row.id,
                source="mt5",
                bid=tick_payload["bid"],
                ask=tick_payload["ask"],
                spread_points=tick_payload.get("spread_points"),
                quoted_at_utc=tick_payload["quoted_at_utc"],
            )
        )
        db.commit()