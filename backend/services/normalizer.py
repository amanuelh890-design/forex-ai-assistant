import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

TimeframeCode = Literal["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN1"]

VALID_TIMEFRAMES: tuple[TimeframeCode, ...] = (
    "M1",
    "M5",
    "M15",
    "M30",
    "H1",
    "H4",
    "D1",
    "W1",
    "MN1",
)

_TIMEFRAME_ALIASES: dict[str, TimeframeCode] = {
    "1": "M1",
    "1M": "M1",
    "M1": "M1",
    "5": "M5",
    "5M": "M5",
    "M5": "M5",
    "15": "M15",
    "15M": "M15",
    "M15": "M15",
    "30": "M30",
    "30M": "M30",
    "M30": "M30",
    "60": "H1",
    "1H": "H1",
    "H1": "H1",
    "240": "H4",
    "4H": "H4",
    "H4": "H4",
    "D": "D1",
    "1D": "D1",
    "D1": "D1",
    "DAILY": "D1",
    "W": "W1",
    "1W": "W1",
    "W1": "W1",
    "WEEKLY": "W1",
    "MN": "MN1",
    "MN1": "MN1",
    "1MO": "MN1",
    "MONTHLY": "MN1",
}


def normalize_symbol(raw_symbol: str) -> str:
    """
    Normalize broker/provider symbol strings into canonical 6-letter pairs.
    Examples: 'EUR/USD' -> 'EURUSD', 'gbpusd.raw' -> 'GBPUSD', 'USDJPYm' -> 'USDJPY'.
    """
    cleaned = re.sub(r"[^A-Za-z]", "", raw_symbol.strip().upper())
    if len(cleaned) >= 6:
        core = cleaned[:6]
        if core.isalpha():
            return core
    raise ValueError(f"Invalid Forex symbol format: '{raw_symbol}'")


def split_currency_pair(symbol: str) -> tuple[str, str]:
    """Return (base_currency, quote_currency) from a normalized 6-char symbol."""
    norm = normalize_symbol(symbol)
    return norm[:3], norm[3:6]


def infer_pip_size(symbol: str, digits: int | None = None) -> Decimal:
    """Infer standard pip size (0.01 for JPY pairs, 0.0001 for standard pairs)."""
    _, quote = split_currency_pair(symbol)
    if quote == "JPY":
        return Decimal("0.010000")
    if digits == 3:
        return Decimal("0.010000")
    return Decimal("0.000100")


def normalize_timeframe(raw_tf: str) -> TimeframeCode:
    """Map TradingView, MT5, or human timeframe labels into canonical TimeframeCode."""
    key = raw_tf.strip().upper()
    if key in _TIMEFRAME_ALIASES:
        return _TIMEFRAME_ALIASES[key]
    raise ValueError(f"Unsupported timeframe: '{raw_tf}'")


def epoch_to_utc(timestamp_seconds: int | float) -> datetime:
    """Convert Unix epoch seconds into a timezone-aware UTC datetime."""
    return datetime.fromtimestamp(float(timestamp_seconds), tz=timezone.utc)


def compute_freshness_seconds(
    data_timestamp_utc: datetime,
    reference_utc: datetime | None = None,
) -> float:
    """Return non-negative age of a data point in seconds."""
    now_utc = reference_utc or datetime.now(timezone.utc)
    if data_timestamp_utc.tzinfo is None:
        data_timestamp_utc = data_timestamp_utc.replace(tzinfo=timezone.utc)
    age = (now_utc - data_timestamp_utc).total_seconds()
    return round(max(0.0, age), 2)