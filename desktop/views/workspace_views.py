import json
from typing import Any, Callable

from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QDoubleSpinBox,
    QFormLayout,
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
    """Table view displaying persisted TradingSignal audit rows, outcome controls & KPIs."""

    def __init__(
        self,
        on_refresh: Callable[[], None],
        on_update_outcome: Callable[[int, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_update_outcome = on_update_outcome

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Persisted Trading Signals & Performance Journal")
        title.setStyleSheet("font-weight: 700; font-size: 15px;")
        refresh_btn = QPushButton("Refresh Signals")
        refresh_btn.setObjectName("PrimaryButton")
        refresh_btn.clicked.connect(on_refresh)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        self.perf_label = QLabel(
            "Closed: 0  |  Win Rate: 0.0%  |  Net R: 0.00R  |  Expectancy: 0.00R  |  Avg R:R: 0.00"
        )
        self.perf_label.setStyleSheet(
            f"background-color: {COLORS['bg_card']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        layout.addWidget(self.perf_label)

        action_row = QHBoxLayout()
        action_lbl = QLabel("Selected Signal Outcome:")
        action_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
        action_row.addWidget(action_lbl)

        for btn_text, status_val, color_key in [
            ("Mark WIN", "win", "bullish"),
            ("Mark LOSS", "loss", "bearish"),
            ("Mark BE", "breakeven", "text_primary"),
            ("Mark EXPIRED", "expired", "text_secondary"),
        ]:
            btn = QPushButton(btn_text)
            btn.setStyleSheet(
                f"background-color: {COLORS['bg_input']}; color: {COLORS[color_key]}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 5px; padding: 5px 10px; font-weight: 600;"
            )
            btn.clicked.connect(lambda _checked=False, s=status_val: self._emit_outcome(s))
            action_row.addWidget(btn)
        action_row.addStretch()
        layout.addLayout(action_row)

        self.table = QTableWidget(0, 10)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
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
                "Outcome",
                "Created (UTC)",
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

    def _emit_outcome(self, outcome_status: str) -> None:
        if self._on_update_outcome is None:
            return
        row = self.table.currentRow()
        if row < 0:
            return
        id_item = self.table.item(row, 0)
        if id_item and id_item.text().isdigit():
            self._on_update_outcome(int(id_item.text()), outcome_status)

    def set_performance(self, perf: dict[str, Any]) -> None:
        closed = perf.get("closed_trades", 0)
        wr = perf.get("win_rate_pct", 0.0)
        net_r = perf.get("net_r_multiple", 0.0)
        exp_r = perf.get("expectancy_r", 0.0)
        avg_rr = perf.get("avg_risk_reward", 0.0)
        wins = perf.get("wins", 0)
        losses = perf.get("losses", 0)
        self.perf_label.setText(
            f"Closed: {closed} ({wins}W / {losses}L)  |  Win Rate: {wr:.2f}%  |  "
            f"Net R: {net_r:+.2f}R  |  Expectancy: {exp_r:+.2f}R  |  Avg R:R: {avg_rr:.2f}"
        )

    def populate(self, signals: list[dict[str, Any]]) -> None:
        self.table.setRowCount(len(signals))
        for r, item in enumerate(signals):
            entry = (
                f"{item['entry_zone_low']} - {item['entry_zone_high']}"
                if item.get("entry_zone_low")
                else "—"
            )
            outcome = str(item.get("outcome_status") or "pending").upper()
            values = [
                str(item.get("id", "")),
                str(item.get("symbol", "")),
                str(item.get("timeframe", "")),
                str(item.get("decision", "")),
                entry,
                str(item.get("stop_loss") or "—"),
                str(item.get("take_profit_1") or "—"),
                str(item.get("risk_reward_ratio") or "—"),
                outcome,
                str(item.get("created_at_utc", ""))[:19],
            ]
            for c, val in enumerate(values):
                cell = QTableWidgetItem(val)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == 8:
                    if outcome == "WIN":
                        cell.setForeground(QColor(COLORS["bullish"]))
                    elif outcome == "LOSS":
                        cell.setForeground(QColor(COLORS["bearish"]))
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

    def __init__(
        self,
        on_refresh: Callable[[], None],
        on_test_email: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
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
        self._on_test_email = on_test_email
        self.test_email_btn = QPushButton("Send Test Alert Email")
        self.test_email_btn.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        self.test_email_btn.clicked.connect(self._handle_test_email)
        top_row.addStretch()
        top_row.addWidget(self.test_email_btn)
        top_row.addWidget(self.refresh_btn)
        s_layout.addLayout(top_row)

        self.status_box = QTextEdit()
        self.status_box.setReadOnly(True)
        self.status_box.setStyleSheet("font-family: 'Consolas', monospace; font-size: 12px;")
        s_layout.addWidget(self.status_box, stretch=1)
        layout.addWidget(status_card, stretch=1)

    def _handle_test_email(self) -> None:
        if self._on_test_email is not None:
            self.test_email_btn.setEnabled(False)
            self.test_email_btn.setText("Sending Test Email...")
            self._on_test_email()

    def set_test_email_result(self, text: str) -> None:
        self.test_email_btn.setEnabled(True)
        self.test_email_btn.setText("Send Test Alert Email")
        self.status_box.append(f"\n--- Email Alert Test ---\n{text}")

    def _handle_refresh(self) -> None:
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Checking...")
        self._on_refresh()

    def set_status_payload(self, payload: dict[str, Any]) -> None:
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Check All Connections")
        self.status_box.setPlainText(json.dumps(payload, indent=2, default=str))

class WatchlistScannerView(QWidget):
    """Multi-pair institutional watchlist scanner highlighting >70.0% confidence setups."""

    def __init__(
        self,
        on_scan: Callable[[bool], None],
        on_open_symbol: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_scan = on_scan
        self._on_open_symbol = on_open_symbol

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        card, c_layout = _make_card("Multi-Pair Institutional Watchlist Scanner (EURUSD, GBPUSD, USDJPY, XAUUSD)")
        ctrl_row = QHBoxLayout()

        self.summary_lbl = QLabel(
            "Scans core watchlist pairs against the >70.0% multi-pillar institutional confidence threshold."
        )
        self.summary_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
        ctrl_row.addWidget(self.summary_lbl)
        ctrl_row.addStretch()

        self.scan_live_btn = QPushButton("Scan Live Watchlist (MT5)")
        self.scan_live_btn.setObjectName("PrimaryButton")
        self.scan_live_btn.clicked.connect(lambda: self._trigger(use_demo=False))
        ctrl_row.addWidget(self.scan_live_btn)

        self.scan_demo_btn = QPushButton("Scan Demo Watchlist")
        self.scan_demo_btn.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        self.scan_demo_btn.clicked.connect(lambda: self._trigger(use_demo=True))
        ctrl_row.addWidget(self.scan_demo_btn)

        c_layout.addLayout(ctrl_row)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels([
            "Symbol",
            "TF",
            "Decision",
            "Confidence",
            "Gate (>70%)",
            "Tech / Fund / Sent",
            "Entry Zone",
            "Stop Loss / TP1",
            "Gate / Filter Note",
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._handle_row_double_click)
        c_layout.addWidget(self.table, stretch=1)

        hint = QLabel("Tip: Double-click any row to load that pair into the main candlestick chart.")
        hint.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        c_layout.addWidget(hint)

        layout.addWidget(card, stretch=1)

    def _trigger(self, use_demo: bool) -> None:
        self.scan_live_btn.setEnabled(False)
        self.scan_demo_btn.setEnabled(False)
        self.summary_lbl.setText("Scanning EURUSD, GBPUSD, USDJPY, XAUUSD...")
        self._on_scan(use_demo)

    def set_scan_error(self, message: str) -> None:
        self.scan_live_btn.setEnabled(True)
        self.scan_demo_btn.setEnabled(True)
        self.summary_lbl.setText(f"Scan failed: {message}")

    def set_scan_payload(self, payload: dict[str, Any]) -> None:
        self.scan_live_btn.setEnabled(True)
        self.scan_demo_btn.setEnabled(True)

        rows = payload.get("results", [])
        errors = payload.get("errors", [])
        qualified = payload.get("qualified_count", 0)
        tf = payload.get("timeframe", "H1")
        self.summary_lbl.setText(
            f"Scanned {len(rows)} pairs ({tf}) • {qualified} setup(s) qualified (>70.0%)"
            + (f" • {len(errors)} unavailable" if errors else "")
        )

        self.table.setRowCount(len(rows))
        for r_idx, item in enumerate(rows):
            is_qual = bool(item.get("institutional_qualified"))
            conf = float(item.get("confidence_score", 0.0))
            pillars = item.get("pillar_scores", {})
            p_str = (
                f"{pillars.get('technical_score', 0):.0f} / "
                f"{pillars.get('fundamental_score', 0):.0f} / "
                f"{pillars.get('sentiment_score', 0):.0f}"
            )
            e_low, e_high = item.get("entry_zone_low"), item.get("entry_zone_high")
            entry_str = f"{e_low} - {e_high}" if (e_low is not None and e_high is not None) else "—"
            sl, tp1 = item.get("stop_loss"), item.get("take_profit_1")
            sl_tp_str = f"SL {sl} | TP1 {tp1}" if (sl is not None and tp1 is not None) else "—"
            reasons = item.get("no_trade_reasons") or []
            note = "QUALIFIED (>70%)" if is_qual else (reasons[0] if reasons else "Below threshold")

            cells = [
                str(item.get("symbol", "")),
                str(item.get("timeframe", tf)),
                str(item.get("decision", "NO TRADE")),
                f"{conf:.2f}%",
                "PASS" if is_qual else "BLOCKED",
                p_str,
                entry_str,
                sl_tp_str,
                note,
            ]
            for c_idx, val in enumerate(cells):
                cell = QTableWidgetItem(val)
                if is_qual:
                    cell.setForeground(QColor(COLORS["bullish"]))
                elif c_idx in (2, 4):
                    cell.setForeground(QColor(COLORS["text_secondary"]))
                self.table.setItem(r_idx, c_idx, cell)

    def _handle_row_double_click(self, row: int, _col: int) -> None:
        sym_item = self.table.item(row, 0)
        if sym_item and sym_item.text():
            self._on_open_symbol(sym_item.text().strip())


class RiskCalculatorView(QWidget):
    """Deterministic institutional Position Size & Risk Calculator."""

    def __init__(
        self,
        on_calculate: Callable[[dict[str, Any]], None],
        on_autofill: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_calculate = on_calculate
        self._on_autofill = on_autofill

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        card, c_layout = _make_card("Institutional Position Size & Risk Calculator (Analysis-Only)")
        form = QFormLayout()
        form.setSpacing(8)

        self.symbol_input = QLineEdit("EURUSD")
        self.balance_input = QDoubleSpinBox()
        self.balance_input.setRange(10.0, 100_000_000.0)
        self.balance_input.setDecimals(2)
        self.balance_input.setValue(10000.0)
        self.balance_input.setPrefix("$ ")

        self.risk_pct_input = QDoubleSpinBox()
        self.risk_pct_input.setRange(0.05, 10.0)
        self.risk_pct_input.setSingleStep(0.25)
        self.risk_pct_input.setDecimals(2)
        self.risk_pct_input.setValue(1.0)
        self.risk_pct_input.setSuffix(" %")

        self.entry_input = QDoubleSpinBox()
        self.entry_input.setRange(0.00001, 1_000_000.0)
        self.entry_input.setDecimals(5)
        self.entry_input.setValue(1.08500)

        self.sl_input = QDoubleSpinBox()
        self.sl_input.setRange(0.00001, 1_000_000.0)
        self.sl_input.setDecimals(5)
        self.sl_input.setValue(1.08100)

        self.tp_input = QDoubleSpinBox()
        self.tp_input.setRange(0.0, 1_000_000.0)
        self.tp_input.setDecimals(5)
        self.tp_input.setValue(1.09300)

        form.addRow("Symbol:", self.symbol_input)
        form.addRow("Account Balance (USD):", self.balance_input)
        form.addRow("Risk per Trade (%):", self.risk_pct_input)
        form.addRow("Entry Price:", self.entry_input)
        form.addRow("Stop Loss:", self.sl_input)
        form.addRow("Take Profit (optional):", self.tp_input)
        c_layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.autofill_btn = QPushButton("Auto-Fill from Active Analysis")
        self.autofill_btn.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        self.autofill_btn.clicked.connect(self._on_autofill)

        self.calc_btn = QPushButton("Calculate Position Size")
        self.calc_btn.setObjectName("PrimaryButton")
        self.calc_btn.clicked.connect(self._handle_calculate)

        btn_row.addWidget(self.autofill_btn)
        btn_row.addWidget(self.calc_btn)
        btn_row.addStretch()
        c_layout.addLayout(btn_row)
        layout.addWidget(card)

        res_card, r_layout = _make_card("Calculated Position Sizing Output")
        self.result_box = QTextEdit()
        self.result_box.setReadOnly(True)
        self.result_box.setStyleSheet("font-family: 'Consolas', monospace; font-size: 13px;")
        self.result_box.setPlainText("Enter parameters or click 'Auto-Fill from Active Analysis', then calculate.")
        r_layout.addWidget(self.result_box, stretch=1)
        layout.addWidget(res_card, stretch=1)

    def apply_autofill(self, symbol: str, entry: float, sl: float, tp: float | None = None) -> None:
        self.symbol_input.setText(symbol)
        self.entry_input.setValue(entry)
        self.sl_input.setValue(sl)
        self.tp_input.setValue(tp if tp is not None else 0.0)

    def _handle_calculate(self) -> None:
        tp_val = self.tp_input.value()
        params = {
            "symbol": self.symbol_input.text().strip().upper() or "EURUSD",
            "account_balance": float(self.balance_input.value()),
            "risk_percent": float(self.risk_pct_input.value()),
            "entry_price": float(self.entry_input.value()),
            "stop_loss": float(self.sl_input.value()),
            "take_profit": float(tp_val) if tp_val > 0 else None,
        }
        self.calc_btn.setEnabled(False)
        self._on_calculate(params)

    def set_result(self, payload: dict[str, Any]) -> None:
        self.calc_btn.setEnabled(True)
        lines = [
            f"Symbol:              {payload['symbol']} ({payload['direction']})",
            f"Recommended Size:    {payload['recommended_lots']:.2f} Standard Lots "
            f"({payload['mini_lots']:.2f} mini / {payload['micro_lots']:.0f} micro / {payload['units']:,} units)",
            f"Target Risk:         ${payload['risk_amount_usd']:,.2f} ({payload['risk_percent']:.2f}% of ${payload['account_balance_usd']:,.2f})",
            f"Stop Distance:       {payload['stop_distance_pips']:.2f} pips (Pip Value: ${payload['pip_value_per_standard_lot_usd']:.2f}/lot)",
        ]
        if payload.get("risk_reward_ratio") is not None:
            lines.append(
                f"Projected Reward:    ${payload['potential_profit_usd']:,.2f} (R:R {payload['risk_reward_ratio']:.2f}:1)"
            )
        warnings = payload.get("warnings") or []
        if warnings:
            lines.append("")
            lines.append("WARNINGS:")
            for w in warnings:
                lines.append(f"  - {w}")
        self.result_box.setPlainText("\n".join(lines))

    def set_error(self, message: str) -> None:
        self.calc_btn.setEnabled(True)
        self.result_box.setPlainText(f"Calculation error: {message}")
