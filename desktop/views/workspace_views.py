import json
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from desktop.styles.theme import COLORS
from desktop.widgets.candlestick_chart import CandlestickChartWidget


def _make_card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    lbl = QLabel(title)
    lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {COLORS['text_primary']};")
    layout.addWidget(lbl)
    return card, layout


class OverviewChartView(QWidget):
    """Primary workstation view: Interactive SMC Candlestick Chart + Trade Plan Card."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        chart_card = QFrame()
        chart_card.setObjectName("Card")
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(12, 12, 12, 12)
        self.chart_widget = CandlestickChartWidget()
        chart_layout.addWidget(self.chart_widget)
        splitter.addWidget(chart_card)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        decision_card, d_layout = _make_card("AI Decision & Risk-Gated Trade Plan")
        self.decision_badge = QLabel("AWAITING ANALYSIS")
        self.decision_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.decision_badge.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; color: {COLORS['text_primary']}; "
            "font-weight: 800; font-size: 15px; padding: 10px; border-radius: 6px;"
        )
        d_layout.addWidget(self.decision_badge)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.level_labels: dict[str, QLabel] = {}
        fields = [
            ("composite_score", "Composite Score:"),
            ("confidence", "Confidence (Baseline):"),
            ("entry_zone", "Entry Zone:"),
            ("stop_loss", "Stop Loss:"),
            ("take_profit_1", "Take Profit 1:"),
            ("take_profit_2", "Take Profit 2:"),
            ("risk_reward", "Risk / Reward:"),
            ("pillar_scores", "Tech / Fund / Sent:"),
        ]
        for row_idx, (key, title) in enumerate(fields):
            k_lbl = QLabel(title)
            k_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            v_lbl = QLabel("—")
            v_lbl.setStyleSheet("font-weight: 600;")
            grid.addWidget(k_lbl, row_idx, 0)
            grid.addWidget(v_lbl, row_idx, 1)
            self.level_labels[key] = v_lbl
        d_layout.addLayout(grid)

        self.invalidation_box = QTextEdit()
        self.invalidation_box.setReadOnly(True)
        self.invalidation_box.setMaximumHeight(74)
        self.invalidation_box.setPlaceholderText("Invalidation criteria & NO TRADE gate notes...")
        d_layout.addWidget(self.invalidation_box)
        right_layout.addWidget(decision_card)

        summary_card, s_layout = _make_card("Executive AI Reasoning Summary")
        self.executive_summary = QTextEdit()
        self.executive_summary.setReadOnly(True)
        self.executive_summary.setPlaceholderText(
            "Select a pair and click 'Run Live Analysis' or 'Run Demo Simulation' to generate structured intelligence."
        )
        s_layout.addWidget(self.executive_summary)
        right_layout.addWidget(summary_card, stretch=1)

        splitter.addWidget(right_panel)
        splitter.setSizes([780, 420])
        root.addWidget(splitter)

    def update_data(self, bundle: dict[str, Any]) -> None:
        self.chart_widget.render_analysis(bundle)

        decision = bundle.get("decision", {})
        label = decision.get("decision", "NEUTRAL")
        if "BUY" in label:
            bg = COLORS["bullish"]
        elif "SELL" in label:
            bg = COLORS["bearish"]
        elif label == "NO TRADE":
            bg = COLORS["warning"]
        else:
            bg = COLORS["neutral"]

        self.decision_badge.setText(label)
        self.decision_badge.setStyleSheet(
            f"background-color: {bg}; color: #FFFFFF; font-weight: 800; "
            "font-size: 15px; padding: 10px; border-radius: 6px;"
        )

        tp = decision.get("trade_plan", {})
        pillars = decision.get("pillar_scores", {})
        conf = decision.get("confidence_assessment", {})

        self.level_labels["composite_score"].setText(str(decision.get("composite_score", "—")))
        self.level_labels["confidence"].setText(f"{conf.get('score', '—')}% (Uncalibrated)")
        if tp.get("entry_zone_low") is not None:
            self.level_labels["entry_zone"].setText(
                f"{tp['entry_zone_low']} – {tp['entry_zone_high']}"
            )
        else:
            self.level_labels["entry_zone"].setText("None (No Setup)")

        self.level_labels["stop_loss"].setText(str(tp.get("stop_loss") or "—"))
        self.level_labels["take_profit_1"].setText(str(tp.get("take_profit_1") or "—"))
        self.level_labels["take_profit_2"].setText(str(tp.get("take_profit_2") or "—"))
        self.level_labels["risk_reward"].setText(
            f"1 : {tp['risk_reward_ratio']}" if tp.get("risk_reward_ratio") else "—"
        )
        self.level_labels["pillar_scores"].setText(
            f"{pillars.get('technical_score', 0)} / {pillars.get('fundamental_score', 0)} / {pillars.get('sentiment_score', 0)}"
        )

        reasons = decision.get("no_trade_reasons", [])
        if reasons:
            self.invalidation_box.setPlainText(
                "NO TRADE GATE ACTIVE:\n• " + "\n• ".join(reasons)
            )
        else:
            self.invalidation_box.setPlainText(tp.get("invalidation_criteria", ""))

        report = bundle.get("ai_synthesis", {}).get("report", {})
        text_blocks = [
            f"EXECUTIVE SUMMARY:\n{report.get('executive_summary', '')}",
            f"TRADE PLAN RATIONALE:\n{report.get('trade_plan_rationale', '')}",
            f"DATA FRESHNESS:\n{report.get('data_freshness_summary', '')}",
        ]
        self.executive_summary.setPlainText("\n\n".join(text_blocks))


class JsonSectionView(QWidget):
    """Clean structured inspector view for Technical, Fundamental, Sentiment, or Calendar pillars."""

    def __init__(self, title: str, subtitle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        card, c_layout = _make_card(title)
        sub = QLabel(subtitle)
        sub.setStyleSheet(f"color: {COLORS['text_secondary']};")
        c_layout.addWidget(sub)

        self.narrative_box = QTextEdit()
        self.narrative_box.setReadOnly(True)
        self.narrative_box.setMaximumHeight(140)
        c_layout.addWidget(self.narrative_box)

        self.json_box = QTextEdit()
        self.json_box.setReadOnly(True)
        self.json_box.setStyleSheet("font-family: 'Consolas', monospace; font-size: 12px;")
        c_layout.addWidget(self.json_box, stretch=1)

        layout.addWidget(card)

    def set_content(self, narrative: str, structured_data: Any) -> None:
        self.narrative_box.setPlainText(narrative)
        self.json_box.setPlainText(json.dumps(structured_data, indent=2, default=str))


class SignalsHistoryView(QWidget):
    """Table view displaying persisted TradingSignal audit rows from Neon PostgreSQL."""

    def __init__(self, on_refresh: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Persisted Trading Signals & Decision Audit Log")
        title.setStyleSheet("font-weight: 700; font-size: 15px;")
        refresh_btn = QPushButton("Refresh Signals")
        refresh_btn.setObjectName("PrimaryButton")
        refresh_btn.clicked.connect(on_refresh)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        self.table = QTableWidget(0, 9)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(
            [
                "ID",
                "Symbol",
                "TF",
                "Decision",
                "Entry Zone",
                "Stop Loss",
                "TP 1",
                "R:R",
                "Created (UTC)",
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

    def populate(self, signals: list[dict[str, Any]]) -> None:
        self.table.setRowCount(len(signals))
        for r, item in enumerate(signals):
            entry = (
                f"{item['entry_zone_low']} - {item['entry_zone_high']}"
                if item.get("entry_zone_low")
                else "—"
            )
            values = [
                str(item.get("id", "")),
                str(item.get("symbol", "")),
                str(item.get("timeframe", "")),
                str(item.get("decision", "")),
                entry,
                str(item.get("stop_loss") or "—"),
                str(item.get("take_profit_1") or "—"),
                str(item.get("risk_reward_ratio") or "—"),
                str(item.get("created_at_utc", ""))[:19],
            ]
            for c, val in enumerate(values):
                cell = QTableWidgetItem(val)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, c, cell)


class AiChatView(QWidget):
    """Natural-language AI Forex Analyst chat console backed by Gemini tool calling."""

    def __init__(self, on_send_query: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.on_send_query = on_send_query
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        card, c_layout = _make_card("Interactive AI Forex Analyst (Tool-Grounded Q&A)")
        note = QLabel(
            "Ask about market structure, macro catalysts, retail vs. institutional sentiment, or why a setup was gated NO TRADE."
        )
        note.setStyleSheet(f"color: {COLORS['text_secondary']};")
        c_layout.addWidget(note)

        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText("Conversation transcript will appear here...")
        c_layout.addWidget(self.transcript, stretch=1)

        quick_row = QHBoxLayout()
        for prompt_text in (
            "Summarize the active pair setup and invalidation level",
            "Are there any upcoming high-impact USD or EUR events?",
            "Why would a setup trigger NO TRADE?",
        ):
            chip = QPushButton(prompt_text)
            chip.setStyleSheet(
                f"background-color: {COLORS['bg_input']}; color: {COLORS['text_secondary']}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 12px; padding: 4px 10px; font-size: 11px;"
            )
            chip.clicked.connect(lambda _checked=False, p=prompt_text: self._submit(p))
            quick_row.addWidget(chip)
        quick_row.addStretch()
        c_layout.addLayout(quick_row)

        input_row = QHBoxLayout()
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask the Forex AI Assistant...")
        self.input_box.returnPressed.connect(lambda: self._submit(self.input_box.text()))
        self.send_btn = QPushButton("Ask AI")
        self.send_btn.setObjectName("PrimaryButton")
        self.send_btn.clicked.connect(lambda: self._submit(self.input_box.text()))
        input_row.addWidget(self.input_box, stretch=1)
        input_row.addWidget(self.send_btn)
        c_layout.addLayout(input_row)

        layout.addWidget(card)

    def _submit(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        self.input_box.clear()
        self.append_message("You", cleaned)
        self.on_send_query(cleaned)

    def append_message(self, sender: str, message: str) -> None:
        self.transcript.append(f"<b>{sender}:</b> {message}<br>")


class IntegrationsGuardrailsView(QWidget):
    """System health, data provider status, and read-only safety verification view."""

    def __init__(self, on_refresh: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        guard_card, g_layout = _make_card("Hard Safety & Architecture Guardrails")
        guard_lbl = QLabel(
            "• Automatic trade execution is permanently disabled (ENABLE_AUTO_TRADING=False).\n"
            "• MetaTrader 5 integration operates strictly in read-only market & account telemetry mode.\n"
            "• All indicators, entry zones, stop-loss, take-profit, and R:R values are computed deterministically in Python.\n"
            "• Gemini AI synthesizes verified tool outputs and never fabricates missing feeds."
        )
        guard_lbl.setStyleSheet(f"color: {COLORS['bullish']}; font-weight: 600;")
        g_layout.addWidget(guard_lbl)
        layout.addWidget(guard_card)

        status_card, s_layout = _make_card("Connected Data Integrations & Cloud Infrastructure")
        top_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Check All Connections")
        self.refresh_btn.setObjectName("PrimaryButton")
        self.refresh_btn.clicked.connect(self._handle_refresh)
        self._on_refresh = on_refresh
        top_row.addStretch()
        top_row.addWidget(self.refresh_btn)
        s_layout.addLayout(top_row)

        self.status_box = QTextEdit()
        self.status_box.setReadOnly(True)
        self.status_box.setStyleSheet("font-family: 'Consolas', monospace; font-size: 12px;")
        s_layout.addWidget(self.status_box, stretch=1)
        layout.addWidget(status_card, stretch=1)

    def _handle_refresh(self) -> None:
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Checking...")
        self._on_refresh()

    def set_status_payload(self, payload: dict[str, Any]) -> None:
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Check All Connections")
        self.status_box.setPlainText(json.dumps(payload, indent=2, default=str))