from __future__ import annotations

import math
from typing import Any

from backend.services.normalizer import normalize_symbol


def calculate_position_size(
    symbol: str,
    account_balance: float,
    risk_percent: float,
    entry_price: float,
    stop_loss: float,
    take_profit: float | None = None,
) -> dict[str, Any]:
    """
    Deterministic institutional position-sizing calculator (USD account currency).
    Never places orders; computes exact lot sizes, pip risk, and R:R.
    """
    canonical_symbol = normalize_symbol(symbol)
    if account_balance <= 0:
        raise ValueError("account_balance must be greater than 0.")
    if not (0.05 <= risk_percent <= 10.0):
        raise ValueError("risk_percent must be between 0.05% and 10.0%.")
    if entry_price <= 0 or stop_loss <= 0:
        raise ValueError("entry_price and stop_loss must be greater than 0.")
    if math.isclose(entry_price, stop_loss, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("entry_price and stop_loss cannot be identical.")

    direction = "BUY" if entry_price > stop_loss else "SELL"
    price_diff = abs(entry_price - stop_loss)
    risk_amount_usd = round(account_balance * (risk_percent / 100.0), 2)

    is_gold = canonical_symbol.startswith("XAU")
    is_jpy = canonical_symbol.endswith("JPY")
    base_ccy = canonical_symbol[:3]
    quote_ccy = canonical_symbol[3:6]

    if is_gold:
        pip_size = 0.1
        units_per_lot = 100.0
        risk_per_standard_lot_usd = price_diff * units_per_lot
        pip_value_per_lot = pip_size * units_per_lot  # $10 per 0.10 move on 1.00 lot
    elif quote_ccy == "USD":
        pip_size = 0.0001
        units_per_lot = 100_000.0
        risk_per_standard_lot_usd = price_diff * units_per_lot
        pip_value_per_lot = pip_size * units_per_lot  # $10.00 per pip
    elif base_ccy == "USD":
        pip_size = 0.01 if is_jpy else 0.0001
        units_per_lot = 100_000.0
        risk_per_standard_lot_usd = (price_diff * units_per_lot) / entry_price
        pip_value_per_lot = (pip_size * units_per_lot) / entry_price
    else:
        pip_size = 0.01 if is_jpy else 0.0001
        units_per_lot = 100_000.0
        pip_value_per_lot = 10.0
        risk_per_standard_lot_usd = (price_diff / pip_size) * pip_value_per_lot

    stop_distance_pips = round(price_diff / pip_size, 2)
    raw_lots = risk_amount_usd / risk_per_standard_lot_usd if risk_per_standard_lot_usd > 0 else 0.0
    # Floor to broker 0.01 lot increment so actual risk never exceeds target risk
    recommended_lots = math.floor(round(raw_lots * 100.0, 9)) / 100.0

    rr_ratio: float | None = None
    potential_profit_usd: float | None = None
    if take_profit is not None and take_profit > 0:
        tp_diff = (take_profit - entry_price) if direction == "BUY" else (entry_price - take_profit)
        if tp_diff > 0:
            rr_ratio = round(tp_diff / price_diff, 2)
            potential_profit_usd = round(recommended_lots * risk_per_standard_lot_usd * rr_ratio, 2)

    warnings: list[str] = []
    if risk_percent > 2.0:
        warnings.append(
            f"Institutional risk warning: {risk_percent:.2f}% exceeds the standard 2.0% per-trade cap."
        )
    if recommended_lots < 0.01:
        warnings.append(
            "Computed size is below 0.01 micro-lot minimum. Increase account balance or tighten stop distance."
        )

    return {
        "analysis_only": True,
        "symbol": canonical_symbol,
        "direction": direction,
        "account_balance_usd": round(account_balance, 2),
        "risk_percent": round(risk_percent, 2),
        "risk_amount_usd": risk_amount_usd,
        "entry_price": entry_price,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "pip_size": pip_size,
        "stop_distance_pips": stop_distance_pips,
        "pip_value_per_standard_lot_usd": round(pip_value_per_lot, 2),
        "recommended_lots": round(recommended_lots, 2),
        "mini_lots": round(recommended_lots * 10.0, 2),
        "micro_lots": round(recommended_lots * 100.0, 2),
        "units": int(round(recommended_lots * units_per_lot)),
        "risk_reward_ratio": rr_ratio,
        "potential_profit_usd": potential_profit_usd,
        "warnings": warnings,
    }
