from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPicture
from PySide6.QtWidgets import QGraphicsRectItem, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from desktop.styles.theme import COLORS


class CandlestickItem(pg.GraphicsObject):
    """Custom GPU-friendly pyqtgraph GraphicsObject for OHLC candlesticks."""

    def __init__(self, candles: list[dict[str, Any]]) -> None:
        super().__init__()
        self.candles = candles
        self.picture = QPicture()
        self._generate_picture()

    def _generate_picture(self) -> None:
        painter = QPainter(self.picture)
        w = 0.34
        bull_pen = pg.mkPen(COLORS["bullish"], width=1.1)
        bull_brush = pg.mkBrush(COLORS["bullish"])
        bear_pen = pg.mkPen(COLORS["bearish"], width=1.1)
        bear_brush = pg.mkBrush(COLORS["bearish"])

        for idx, bar in enumerate(self.candles):
            o = float(bar["open"])
            h = float(bar["high"])
            l = float(bar["low"])
            c = float(bar["close"])

            if c >= o:
                painter.setPen(bull_pen)
                painter.setBrush(bull_brush)
            else:
                painter.setPen(bear_pen)
                painter.setBrush(bear_brush)

            painter.drawLine(QPointF(idx, l), QPointF(idx, h))
            body_bottom = min(o, c)
            body_height = max(abs(c - o), 1e-6)
            painter.drawRect(QRectF(idx - w, body_bottom, w * 2.0, body_height))

        painter.end()

    def paint(self, painter: QPainter, *args: Any) -> None:
        painter.drawPicture(0, 0, self.picture)

    def boundingRect(self) -> QRectF:
        return QRectF(self.picture.boundingRect())


class CandlestickChartWidget(QWidget):
    """Interactive institutional chart widget with EMA, SMC zones, and Trade Plan overlays."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header_row = QHBoxLayout()
        self.title_label = QLabel("Interactive Price Action & SMC Chart")
        self.title_label.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.legend_label = QLabel(
            "EMA20 (Cyan) | EMA50 (Amber) | EMA200 (Purple) | Dashed: Entry / SL / TP"
        )
        self.legend_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        header_row.addWidget(self.title_label)
        header_row.addStretch()
        header_row.addWidget(self.legend_label)
        layout.addLayout(header_row)

        pg.setConfigOptions(antialias=True)
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground(COLORS["bg_card"])
        self.plot_widget.showGrid(x=True, y=True, alpha=0.18)
        self.plot_widget.setLabel("left", "Price")
        self.plot_widget.setLabel("bottom", "Candle Index (Recent -> Right)")
        self.plot_widget.getAxis("left").setTextPen(COLORS["text_secondary"])
        self.plot_widget.getAxis("bottom").setTextPen(COLORS["text_secondary"])
        layout.addWidget(self.plot_widget)

    def render_analysis(self, bundle: dict[str, Any]) -> None:
        """Render candles, moving averages, order blocks, FVGs, and trade plan levels."""
        self.plot_widget.clear()

        symbol = bundle.get("symbol", "PAIR")
        timeframe = bundle.get("timeframe", "H1")
        candles: list[dict[str, Any]] = bundle.get("chart_candles", [])
        if not candles:
            self.title_label.setText(f"{symbol} ({timeframe}) — No Candle Series Available")
            return

        self.title_label.setText(
            f"{symbol} ({timeframe}) — {len(candles)} Candles ({bundle.get('candle_source', 'feed')})"
        )

        candle_item = CandlestickItem(candles)
        self.plot_widget.addItem(candle_item)

        closes = np.array([float(c["close"]) for c in candles], dtype=float)
        x_vals = np.arange(len(closes), dtype=float)

        def _ema(arr: np.ndarray, span: int) -> np.ndarray:
            alpha = 2.0 / (span + 1.0)
            out = np.empty_like(arr)
            out[0] = arr[0]
            for i in range(1, len(arr)):
                out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
            return out

        self.plot_widget.plot(x_vals, _ema(closes, 20), pen=pg.mkPen("#0284C7", width=1.5))
        self.plot_widget.plot(x_vals, _ema(closes, 50), pen=pg.mkPen("#F59E0B", width=1.5))
        if len(closes) >= 60:
            self.plot_widget.plot(x_vals, _ema(closes, 200), pen=pg.mkPen("#A855F7", width=1.5))

        tech = bundle.get("technical", {})
        smc = tech.get("smart_money_concepts", {})
        zone_x_start = max(0.0, len(closes) - 25.0)
        zone_width = max(5.0, len(closes) - zone_x_start)

        for ob in smc.get("order_blocks", [])[-3:]:
            z_low = float(ob["zone_low"])
            z_high = float(ob["zone_high"])
            is_bull = ob["type"] == "bullish_ob"
            fill = QColor(16, 185, 129, 38) if is_bull else QColor(239, 68, 68, 38)
            rect = QGraphicsRectItem(zone_x_start, z_low, zone_width, max(z_high - z_low, 1e-6))
            rect.setBrush(pg.mkBrush(fill))
            rect.setPen(pg.mkPen(fill, width=0.5))
            self.plot_widget.addItem(rect)

        for fvg in smc.get("fair_value_gaps", [])[-3:]:
            z_low = float(fvg["zone_low"])
            z_high = float(fvg["zone_high"])
            fill = QColor(59, 130, 246, 30)
            rect = QGraphicsRectItem(zone_x_start, z_low, zone_width, max(z_high - z_low, 1e-6))
            rect.setBrush(pg.mkBrush(fill))
            rect.setPen(pg.mkPen(fill, width=0.5))
            self.plot_widget.addItem(rect)

        trade_plan = bundle.get("decision", {}).get("trade_plan", {})
        level_specs = [
            ("entry_zone_low", "#0284C7", Qt.PenStyle.DashLine, "Entry Low"),
            ("entry_zone_high", "#0284C7", Qt.PenStyle.DashLine, "Entry High"),
            ("stop_loss", COLORS["bearish"], Qt.PenStyle.DashDotLine, "Stop Loss"),
            ("take_profit_1", COLORS["bullish"], Qt.PenStyle.DashLine, "TP 1"),
            ("take_profit_2", COLORS["bullish"], Qt.PenStyle.DotLine, "TP 2"),
        ]
        for key, color, style, label_text in level_specs:
            val = trade_plan.get(key)
            if val is not None:
                line = pg.InfiniteLine(
                    pos=float(val),
                    angle=0,
                    pen=pg.mkPen(color, width=1.4, style=style),
                    label=f"{label_text}: {val}",
                    labelOpts={
                        "position": 0.92,
                        "color": color,
                        "fill": (15, 21, 36, 200),
                    },
                )
                self.plot_widget.addItem(line)

        self.plot_widget.autoRange()