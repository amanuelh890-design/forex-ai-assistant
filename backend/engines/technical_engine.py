from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from backend.services.normalizer import normalize_symbol, normalize_timeframe


class TechnicalAnalysisEngine:
    """Deterministic Python technical and price-action analysis engine."""

    def __init__(self, swing_window: int = 3) -> None:
        self.swing_window = max(2, swing_window)

    @staticmethod
    def candles_to_dataframe(candles: list[dict[str, Any]]) -> pd.DataFrame:
        """Convert normalized OHLC candle dicts into a sorted float64 DataFrame."""
        if not candles:
            raise ValueError("Cannot run technical analysis on an empty candle list.")

        df = pd.DataFrame(candles).copy()
        required = {"open_time_utc", "open", "high", "low", "close"}
        missing = required - set(df.columns)
        if missing:
            raise ValueError(f"Missing required candle columns: {sorted(missing)}")

        for col in ("open", "high", "low", "close"):
            df[col] = df[col].astype(float)
        if "tick_volume" in df.columns:
            df["tick_volume"] = df["tick_volume"].astype(int)
        else:
            df["tick_volume"] = 0

        df["open_time_utc"] = pd.to_datetime(df["open_time_utc"], utc=True)
        df = df.sort_values("open_time_utc").reset_index(drop=True)
        return df

    @staticmethod
    def compute_indicators(df: pd.DataFrame) -> dict[str, Any]:
        """Calculate Moving Averages, Wilder RSI(14), MACD(12,26,9), and Wilder ATR(14)."""
        close = df["close"]
        high = df["high"]
        low = df["low"]

        ema_20 = close.ewm(span=20, adjust=False).mean()
        ema_50 = close.ewm(span=50, adjust=False).mean()
        ema_200 = close.ewm(span=200, adjust=False).mean()
        sma_20 = close.rolling(window=20, min_periods=1).mean()
        sma_50 = close.rolling(window=50, min_periods=1).mean()

        delta = close.diff()
        gain = delta.clip(lower=0.0)
        loss = (-delta).clip(lower=0.0)
        avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0.0, np.nan)
        rsi_series = 100.0 - (100.0 / (1.0 + rs))
        rsi_val = float(rsi_series.iloc[-1]) if pd.notna(rsi_series.iloc[-1]) else 50.0

        ema_12 = close.ewm(span=12, adjust=False).mean()
        ema_26 = close.ewm(span=26, adjust=False).mean()
        macd_line = ema_12 - ema_26
        macd_signal = macd_line.ewm(span=9, adjust=False).mean()
        macd_hist = macd_line - macd_signal

        prev_close = close.shift(1)
        tr = pd.concat(
            [
                high - low,
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_series = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        atr_val = float(atr_series.iloc[-1]) if pd.notna(atr_series.iloc[-1]) else float(tr.mean())
        atr_baseline = float(atr_series.tail(50).mean()) if len(atr_series) >= 5 else atr_val

        volatility_ratio = (atr_val / atr_baseline) if atr_baseline > 0 else 1.0
        if volatility_ratio >= 1.25:
            volatility_regime = "high"
        elif volatility_ratio <= 0.75:
            volatility_regime = "low"
        else:
            volatility_regime = "normal"

        last_close = float(close.iloc[-1])
        return {
            "last_close": round(last_close, 6),
            "ema_20": round(float(ema_20.iloc[-1]), 6),
            "ema_50": round(float(ema_50.iloc[-1]), 6),
            "ema_200": round(float(ema_200.iloc[-1]), 6),
            "sma_20": round(float(sma_20.iloc[-1]), 6),
            "sma_50": round(float(sma_50.iloc[-1]), 6),
            "rsi_14": round(rsi_val, 2),
            "macd": {
                "line": round(float(macd_line.iloc[-1]), 6),
                "signal": round(float(macd_signal.iloc[-1]), 6),
                "histogram": round(float(macd_hist.iloc[-1]), 6),
            },
            "atr_14": round(atr_val, 6),
            "volatility_ratio": round(volatility_ratio, 2),
            "volatility_regime": volatility_regime,
        }

    def detect_swings_and_structure(self, df: pd.DataFrame) -> dict[str, Any]:
        """Identify fractal swing highs/lows, HH/HL/LH/LL labels, BOS, and CHoCH."""
        w = self.swing_window
        highs = df["high"].to_numpy()
        lows = df["low"].to_numpy()
        closes = df["close"].to_numpy()
        times = df["open_time_utc"].tolist()

        swing_highs: list[dict[str, Any]] = []
        swing_lows: list[dict[str, Any]] = []

        for i in range(w, len(df) - w):
            window_h = highs[i - w : i + w + 1]
            window_l = lows[i - w : i + w + 1]

            if highs[i] >= np.max(window_h):
                if not swing_highs or (i - swing_highs[-1]["index"]) > w:
                    label = "SH"
                    if swing_highs:
                        label = "HH" if highs[i] > swing_highs[-1]["price"] else "LH"
                    swing_highs.append(
                        {
                            "index": i,
                            "time_utc": times[i].isoformat(),
                            "price": round(float(highs[i]), 6),
                            "label": label,
                        }
                    )

            if lows[i] <= np.min(window_l):
                if not swing_lows or (i - swing_lows[-1]["index"]) > w:
                    label = "SL"
                    if swing_lows:
                        label = "HL" if lows[i] > swing_lows[-1]["price"] else "LL"
                    swing_lows.append(
                        {
                            "index": i,
                            "time_utc": times[i].isoformat(),
                            "price": round(float(lows[i]), 6),
                            "label": label,
                        }
                    )

        recent_h_labels = [s["label"] for s in swing_highs[-2:]]
        recent_l_labels = [s["label"] for s in swing_lows[-2:]]

        if "HH" in recent_h_labels and "HL" in recent_l_labels:
            structure_bias = "bullish"
        elif "LH" in recent_h_labels and "LL" in recent_l_labels:
            structure_bias = "bearish"
        else:
            structure_bias = "ranging"

        bos_events: list[dict[str, Any]] = []
        choch_events: list[dict[str, Any]] = []

        last_sh = swing_highs[-1] if swing_highs else None
        last_sl = swing_lows[-1] if swing_lows else None
        last_close = float(closes[-1])

        if last_sh and last_close > last_sh["price"]:
            event = {
                "direction": "bullish",
                "broken_level": last_sh["price"],
                "close_price": round(last_close, 6),
                "time_utc": times[-1].isoformat(),
            }
            if structure_bias == "bearish":
                choch_events.append(event)
            else:
                bos_events.append(event)

        if last_sl and last_close < last_sl["price"]:
            event = {
                "direction": "bearish",
                "broken_level": last_sl["price"],
                "close_price": round(last_close, 6),
                "time_utc": times[-1].isoformat(),
            }
            if structure_bias == "bullish":
                choch_events.append(event)
            else:
                bos_events.append(event)

        return {
            "structure_bias": structure_bias,
            "swing_highs": swing_highs[-6:],
            "swing_lows": swing_lows[-6:],
            "latest_swing_high": last_sh,
            "latest_swing_low": last_sl,
            "bos_events": bos_events,
            "choch_events": choch_events,
        }

    @staticmethod
    def detect_smc_and_liquidity(
        df: pd.DataFrame,
        atr_14: float,
        swing_highs: list[dict[str, Any]],
        swing_lows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Detect Fair Value Gaps (FVG), Order Blocks (OB), and Liquidity Sweeps."""
        opens = df["open"].to_numpy()
        highs = df["high"].to_numpy()
        lows = df["low"].to_numpy()
        closes = df["close"].to_numpy()
        times = df["open_time_utc"].tolist()

        fvgs: list[dict[str, Any]] = []
        start_idx = max(2, len(df) - 40)
        for i in range(start_idx, len(df)):
            if lows[i] > highs[i - 2]:
                gap_size = lows[i] - highs[i - 2]
                if gap_size >= atr_14 * 0.15:
                    mitigated = bool(np.min(lows[i:]) <= highs[i - 2]) if i < len(df) - 1 else False
                    fvgs.append(
                        {
                            "type": "bullish_fvg",
                            "zone_low": round(float(highs[i - 2]), 6),
                            "zone_high": round(float(lows[i]), 6),
                            "time_utc": times[i].isoformat(),
                            "mitigated": mitigated,
                        }
                    )
            elif highs[i] < lows[i - 2]:
                gap_size = lows[i - 2] - highs[i]
                if gap_size >= atr_14 * 0.15:
                    mitigated = bool(np.max(highs[i:]) >= lows[i - 2]) if i < len(df) - 1 else False
                    fvgs.append(
                        {
                            "type": "bearish_fvg",
                            "zone_low": round(float(highs[i]), 6),
                            "zone_high": round(float(lows[i - 2]), 6),
                            "time_utc": times[i].isoformat(),
                            "mitigated": mitigated,
                        }
                    )

        order_blocks: list[dict[str, Any]] = []
        ob_start = max(1, len(df) - 50)
        for i in range(ob_start, len(df) - 1):
            impulse_body = abs(closes[i + 1] - opens[i + 1])
            if impulse_body < atr_14 * 1.5:
                continue
            if closes[i] < opens[i] and closes[i + 1] > opens[i + 1] and closes[i + 1] > highs[i]:
                order_blocks.append(
                    {
                        "type": "bullish_ob",
                        "zone_low": round(float(lows[i]), 6),
                        "zone_high": round(float(highs[i]), 6),
                        "time_utc": times[i].isoformat(),
                    }
                )
            elif closes[i] > opens[i] and closes[i + 1] < opens[i + 1] and closes[i + 1] < lows[i]:
                order_blocks.append(
                    {
                        "type": "bearish_ob",
                        "zone_low": round(float(lows[i]), 6),
                        "zone_high": round(float(highs[i]), 6),
                        "time_utc": times[i].isoformat(),
                    }
                )

        sweeps: list[dict[str, Any]] = []
        recent_start = max(0, len(df) - 10)
        for i in range(recent_start, len(df)):
            for sh in swing_highs:
                if sh["index"] < i and highs[i] > sh["price"] and closes[i] < sh["price"]:
                    sweeps.append(
                        {
                            "type": "buy_side_liquidity_sweep",
                            "swept_level": sh["price"],
                            "wick_high": round(float(highs[i]), 6),
                            "close_price": round(float(closes[i]), 6),
                            "time_utc": times[i].isoformat(),
                        }
                    )
                    break
            for sl in swing_lows:
                if sl["index"] < i and lows[i] < sl["price"] and closes[i] > sl["price"]:
                    sweeps.append(
                        {
                            "type": "sell_side_liquidity_sweep",
                            "swept_level": sl["price"],
                            "wick_low": round(float(lows[i]), 6),
                            "close_price": round(float(closes[i]), 6),
                            "time_utc": times[i].isoformat(),
                        }
                    )
                    break

        return {
            "fair_value_gaps": fvgs[-5:],
            "order_blocks": order_blocks[-5:],
            "liquidity_sweeps": sweeps[-4:],
        }

    @staticmethod
    def detect_candlestick_patterns(df: pd.DataFrame) -> list[str]:
        """Detect high-probability price-action candlestick patterns on the latest closed bar."""
        if len(df) < 2:
            return []

        patterns: list[str] = []
        prev = df.iloc[-2]
        curr = df.iloc[-1]

        body = abs(float(curr["close"] - curr["open"]))
        full_range = float(curr["high"] - curr["low"])
        if full_range <= 0:
            return patterns

        upper_wick = float(curr["high"] - max(curr["open"], curr["close"]))
        lower_wick = float(min(curr["open"], curr["close"]) - curr["low"])

        if lower_wick >= max(body * 2.0, full_range * 0.6) and upper_wick <= full_range * 0.2:
            patterns.append("bullish_pin_bar")
        if upper_wick >= max(body * 2.0, full_range * 0.6) and lower_wick <= full_range * 0.2:
            patterns.append("bearish_pin_bar")

        prev_bearish = prev["close"] < prev["open"]
        prev_bullish = prev["close"] > prev["open"]
        curr_bullish = curr["close"] > curr["open"]
        curr_bearish = curr["close"] < curr["open"]

        if prev_bearish and curr_bullish and curr["close"] >= prev["open"] and curr["open"] <= prev["close"]:
            patterns.append("bullish_engulfing")
        if prev_bullish and curr_bearish and curr["close"] <= prev["open"] and curr["open"] >= prev["close"]:
            patterns.append("bearish_engulfing")

        return patterns

    @staticmethod
    def compute_fibonacci_and_levels(
        df: pd.DataFrame,
        swing_highs: list[dict[str, Any]],
        swing_lows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Calculate Fibonacci retracement levels and nearest support/resistance zones."""
        recent_high = float(df["high"].tail(50).max())
        recent_low = float(df["low"].tail(50).min())
        diff = recent_high - recent_low

        fib_levels = {
            "swing_high": round(recent_high, 6),
            "swing_low": round(recent_low, 6),
            "fib_236": round(recent_high - 0.236 * diff, 6),
            "fib_382": round(recent_high - 0.382 * diff, 6),
            "fib_500": round(recent_high - 0.500 * diff, 6),
            "fib_618": round(recent_high - 0.618 * diff, 6),
            "fib_786": round(recent_high - 0.786 * diff, 6),
        }

        resistance_levels = sorted({s["price"] for s in swing_highs[-4:]})
        support_levels = sorted({s["price"] for s in swing_lows[-4:]})

        return {
            "fibonacci": fib_levels,
            "resistance_levels": resistance_levels,
            "support_levels": support_levels,
        }

    def analyze(
        self,
        symbol: str,
        timeframe: str,
        candles: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Run complete technical analysis and compute a composite score (-100 to +100)."""
        canonical_symbol = normalize_symbol(symbol)
        canonical_tf = normalize_timeframe(timeframe)
        df = self.candles_to_dataframe(candles)

        if len(df) < 30:
            raise ValueError(
                f"Insufficient candles ({len(df)}) for reliable technical analysis; minimum 30 required."
            )

        indicators = self.compute_indicators(df)
        structure = self.detect_swings_and_structure(df)
        smc = self.detect_smc_and_liquidity(
            df,
            atr_14=indicators["atr_14"],
            swing_highs=structure["swing_highs"],
            swing_lows=structure["swing_lows"],
        )
        patterns = self.detect_candlestick_patterns(df)
        levels = self.compute_fibonacci_and_levels(
            df,
            swing_highs=structure["swing_highs"],
            swing_lows=structure["swing_lows"],
        )

        score = 0.0

        # 1. Market structure weight (+/- 35)
        if structure["structure_bias"] == "bullish":
            score += 35.0
        elif structure["structure_bias"] == "bearish":
            score -= 35.0

        # 2. BOS / CHoCH confirmation (+/- 15)
        for ev in structure["bos_events"] + structure["choch_events"]:
            score += 15.0 if ev["direction"] == "bullish" else -15.0

        # 3. Moving average alignment (+/- 20 full alignment, +/- 10 pullback alignment)
        last_close = indicators["last_close"]
        if last_close > indicators["ema_20"] > indicators["ema_50"]:
            score += 20.0
        elif indicators["ema_20"] > indicators["ema_50"] and last_close > indicators["ema_50"]:
            score += 10.0
        elif last_close < indicators["ema_20"] < indicators["ema_50"]:
            score -= 20.0
        elif indicators["ema_20"] < indicators["ema_50"] and last_close < indicators["ema_50"]:
            score -= 10.0

        # 4. MACD momentum (+/- 15 line/signal, +/- 8 trend side of zero)
        if indicators["macd"]["histogram"] > 0 and indicators["macd"]["line"] > indicators["macd"]["signal"]:
            score += 15.0
        elif indicators["macd"]["line"] > 0:
            score += 8.0
        elif indicators["macd"]["histogram"] < 0 and indicators["macd"]["line"] < indicators["macd"]["signal"]:
            score -= 15.0
        elif indicators["macd"]["line"] < 0:
            score -= 8.0

        # 5. RSI regime (+/- 10)
        rsi = indicators["rsi_14"]
        if rsi >= 54.0:
            score += 10.0
        elif rsi <= 46.0:
            score -= 10.0

        # 6. Liquidity sweep confirmation (+/- 10)
        for sweep in smc["liquidity_sweeps"][-1:]:
            if sweep["type"] == "sell_side_liquidity_sweep":
                score += 10.0
            elif sweep["type"] == "buy_side_liquidity_sweep":
                score -= 10.0

        clamped_score = round(max(-100.0, min(100.0, score)), 2)
        if clamped_score >= 25.0:
            trend_direction = "bullish"
        elif clamped_score <= -25.0:
            trend_direction = "bearish"
        else:
            trend_direction = "neutral"

        latest_candle_utc = df["open_time_utc"].iloc[-1].to_pydatetime()

        return {
            "symbol": canonical_symbol,
            "timeframe": canonical_tf,
            "candles_analyzed": len(df),
            "candle_timestamp_utc": latest_candle_utc.isoformat(),
            "analyzed_at_utc": datetime.now(timezone.utc).isoformat(),
            "trend_direction": trend_direction,
            "score": clamped_score,
            "market_structure": structure,
            "smart_money_concepts": smc,
            "candlestick_patterns": patterns,
            "indicators": indicators,
            "key_levels": levels,
        }