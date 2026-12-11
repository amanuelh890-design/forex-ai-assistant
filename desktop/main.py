import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop.services.api_client import ApiWorker, BackendApiClient
from desktop.styles.theme import COLORS, DARK_FINANCIAL_QSS
from desktop.views.workspace_views import (
    AiChatView,
    IntegrationsGuardrailsView,
    JsonSectionView,
    OverviewChartView,
    SignalsHistoryView,
    RiskCalculatorView,
    WatchlistScannerView,
)


def _build_demo_candles(symbol: str, count: int = 1000) -> list[dict[str, Any]]:
    """Generate realistic sample OHLC candles when local MT5 terminal is closed."""
    start = datetime.now(timezone.utc) - timedelta(hours=count)
    is_jpy = symbol.upper().endswith("JPY")
    is_gold = symbol.upper().startswith("XAU")
    price = 152.40 if is_jpy else (2640.0 if is_gold else 1.0840)
    step = 0.045 if is_jpy else (1.40 if is_gold else 0.00032)
    wick = 0.030 if is_jpy else (0.95 if is_gold else 0.00022)
    digits = 3 if is_jpy else (2 if is_gold else 5)

    candles: list[dict[str, Any]] = []
    for i in range(count):
        wave = -step * 2.1 if (i % 10 in (7, 8)) else step
        o = round(price, digits)
        c = round(o + wave, digits)
        h = round(max(o, c) + wick, digits)
        l = round(min(o, c) - wick, digits)
        candles.append(
            {
                "open_time_utc": (start + timedelta(hours=i)).isoformat(),
                "open": str(o),
                "high": str(h),
                "low": str(l),
                "close": str(c),
                "tick_volume": 1400 + i * 8,
            }
        )
        price = c
    return candles


class ForexAssistantMainWindow(QMainWindow):
    """Main Windows Desktop Workstation for the Forex AI Assistant."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Forex AI Assistant — Institutional Analysis Workstation (Analysis-Only)")
        self.resize(1380, 860)

        self.api = BackendApiClient()
        self.thread_pool = QThreadPool.globalInstance()
        self.latest_bundle: dict[str, Any] | None = None
        self._backend_proc: subprocess.Popen[Any] | None = None

        self._ensure_backend_running()
        self._build_ui()
        QTimer.singleShot(400, self.refresh_integrations)
        QTimer.singleShot(600, self.refresh_signals)

    def _ensure_backend_running(self) -> None:
        """Start local FastAPI uvicorn server automatically if not already listening."""
        try:
            self.api.get_health()
            return
        except Exception:
            pass

        self._backend_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(25):
            try:
                with httpx.Client(timeout=0.5) as client:
                    if client.get("http://127.0.0.1:8000/healthz").status_code == 200:
                        break
            except Exception:
                time.sleep(0.2)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_vbox = QVBoxLayout(central)
        main_vbox.setContentsMargins(0, 0, 0, 0)
        main_vbox.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(56)
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 8, 16, 8)
        top_layout.setSpacing(10)

        brand = QLabel("FOREX AI ANALYST")
        brand.setStyleSheet("font-weight: 800; font-size: 15px; letter-spacing: 0.8px;")
        top_layout.addWidget(brand)

        safety_pill = QLabel("ANALYSIS ONLY • NO AUTO-TRADING")
        safety_pill.setStyleSheet(
            f"background-color: #ECFDF5; border: 1px solid #A7F3D0; color: {COLORS['bullish']}; "
            "font-weight: 700; font-size: 11px; padding: 4px 10px; border-radius: 10px;"
        )
        top_layout.addWidget(safety_pill)
        top_layout.addSpacing(12)

        top_layout.addWidget(QLabel("Pair:"))
        self.symbol_combo = QComboBox()
        self.symbol_combo.setEditable(True)
        self.symbol_combo.addItems(
            ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD", "XAUUSD"]
        )
        self.symbol_combo.setFixedWidth(115)
        top_layout.addWidget(self.symbol_combo)

        top_layout.addWidget(QLabel("Timeframe:"))
        self.tf_combo = QComboBox()
        self.tf_combo.addItems(["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN1"])
        self.tf_combo.setCurrentText("H1")
        self.tf_combo.setFixedWidth(85)
        top_layout.addWidget(self.tf_combo)

        self.run_live_btn = QPushButton("Run Live Analysis (MT5)")
        self.run_live_btn.setObjectName("PrimaryButton")
        self.run_live_btn.clicked.connect(lambda: self.trigger_analysis(use_demo=False))
        top_layout.addWidget(self.run_live_btn)

        self.run_demo_btn = QPushButton("Run Demo Simulation")
        self.run_demo_btn.setStyleSheet(
            f"background-color: {COLORS['bg_input']}; color: {COLORS['text_primary']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        self.run_demo_btn.clicked.connect(lambda: self.trigger_analysis(use_demo=True))
        top_layout.addWidget(self.run_demo_btn)

        top_layout.addStretch()
        self.status_indicator = QLabel("Ready")
        self.status_indicator.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
        top_layout.addWidget(self.status_indicator)

        main_vbox.addWidget(top_bar)

        body_hbox = QHBoxLayout()
        body_hbox.setContentsMargins(0, 0, 0, 0)
        body_hbox.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(215)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 14, 10, 14)
        side_layout.setSpacing(6)

        self.stack = QStackedWidget()
        self.overview_view = OverviewChartView()
        self.technical_view = JsonSectionView(
            "Technical & Smart Money Concepts Breakdown",
            "Market Structure (HH/HL/LH/LL), BOS/CHoCH, Order Blocks, FVGs, Liquidity Sweeps & Indicators",
        )
        self.fundamental_view = JsonSectionView(
            "Fundamental & Central Bank Outlook",
            "Base vs. Quote Currency Policy Differential, Verified Economic Releases & Analyst Synthesis",
        )
        self.sentiment_view = JsonSectionView(
            "Market Sentiment & Positioning Breakdown",
            "Retail Crowd Positioning (Contrarian) vs. Institutional Positioning & Financial News Polarity",
        )
        self.calendar_view = JsonSectionView(
            "Economic Calendar & Event Risk Monitor",
            "Upcoming High-, Medium-, and Low-Impact Macroeconomic Releases",
        )
        self.sync_feeds_btn = QPushButton("Sync Calendar & News")
        self.sync_feeds_btn.setObjectName("PrimaryButton")
        self.sync_feeds_btn.clicked.connect(self.sync_calendar_and_news)
        self.sync_feeds_btn.setMaximumWidth(210)
        if self.calendar_view.layout() is not None:
            self.calendar_view.layout().insertWidget(1, self.sync_feeds_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.risk_view = RiskCalculatorView(
            on_calculate=self.trigger_position_size_calc,
            on_autofill=self.autofill_risk_calculator,
        )
        self.watchlist_view = WatchlistScannerView(
            on_scan=self.trigger_watchlist_scan,
            on_open_symbol=self._open_symbol_from_watchlist,
        )
        self.signals_view = SignalsHistoryView(
            on_refresh=self.refresh_signals,
            on_update_outcome=self.update_signal_outcome,
        )
        self.chat_view = AiChatView(on_send_query=self.send_chat_query)
        self.integrations_view = IntegrationsGuardrailsView(
            on_refresh=self.refresh_integrations,
            on_test_email=self.trigger_test_email_alert,
        )

        views = [
            ("Market & Chart", self.overview_view),
            ("Watchlist Scanner", self.watchlist_view),
            ("Risk Calculator", self.risk_view),
            ("Technical & SMC", self.technical_view),
            ("Fundamental & Macro", self.fundamental_view),
            ("Sentiment", self.sentiment_view),
            ("Economic Calendar", self.calendar_view),
            ("Signals & History", self.signals_view),
            ("AI Analyst Chat", self.chat_view),
            ("Integrations & Safety", self.integrations_view),
        ]

        self.nav_buttons: list[QPushButton] = []
        for idx, (label, widget) in enumerate(views):
            self.stack.addWidget(widget)
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setProperty("active", idx == 0)
            btn.clicked.connect(lambda _checked=False, i=idx: self._switch_tab(i))
            side_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        side_layout.addStretch()
        body_hbox.addWidget(sidebar)
        body_hbox.addWidget(self.stack, stretch=1)
        main_vbox.addLayout(body_hbox, stretch=1)

    def _switch_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _set_busy(self, busy: bool, status_text: str) -> None:
        self.run_live_btn.setEnabled(not busy)
        self.run_demo_btn.setEnabled(not busy)
        self.status_indicator.setText(status_text)

    def trigger_analysis(self, use_demo: bool = False) -> None:
        symbol = self.symbol_combo.currentText().strip().upper() or "EURUSD"
        timeframe = self.tf_combo.currentText().strip().upper() or "H1"
        self._set_busy(True, f"Analyzing {symbol} ({timeframe})...")

        supplied = _build_demo_candles(symbol, count=1000) if use_demo else None
        worker = ApiWorker(
            self.api.run_analysis,
            symbol=symbol,
            timeframe=timeframe,
            include_mtf=not use_demo,
            supplied_candles=supplied,
        )
        worker.signals.finished.connect(self._on_analysis_complete)
        worker.signals.error.connect(self._on_analysis_error)
        self.thread_pool.start(worker)

    def _on_analysis_complete(self, bundle: dict[str, Any]) -> None:
        self.latest_bundle = bundle
        self._set_busy(
            False,
            f"Updated {bundle.get('symbol')} ({bundle.get('timeframe')}) • {bundle.get('decision', {}).get('decision')}",
        )

        self.overview_view.update_data(bundle)

        report = bundle.get("ai_synthesis", {}).get("report", {})
        self.technical_view.set_content(
            report.get("technical_explanation", ""),
            {
                "technical": bundle.get("technical"),
                "multi_timeframe": bundle.get("multi_timeframe"),
            },
        )
        self.fundamental_view.set_content(
            report.get("fundamental_explanation", ""),
            bundle.get("fundamental"),
        )
        self.sentiment_view.set_content(
            report.get("sentiment_explanation", ""),
            bundle.get("sentiment"),
        )
        self.calendar_view.set_content(
            "\n".join(report.get("upcoming_risk_warnings", [])) or "No imminent high-impact event warnings.",
            bundle.get("event_risk"),
        )
        self.refresh_signals()

    def _on_analysis_error(self, err_msg: str) -> None:
        self._set_busy(False, "Analysis failed")
        QMessageBox.warning(
            self,
            "Analysis Notice",
            f"{err_msg}\n\nTip: If MetaTrader 5 terminal is not currently open, click 'Run Demo Simulation' to test the full pipeline.",
        )


    def sync_calendar_and_news(self) -> None:
        if getattr(self, "_sync_in_flight", False):
            return
        self._sync_in_flight = True
        self.status_indicator.setText("Syncing calendar & news...")
        self.sync_feeds_btn.setEnabled(False)
        self.sync_feeds_btn.setText("Syncing...")

        api_client = self.api
        result_box: dict[str, Any] = {}

        class _FeedSyncThread(QThread):
            def run(self) -> None:
                try:
                    result_box["payload"] = api_client.sync_feeds()
                except Exception as exc:
                    result_box["error"] = str(exc)

        thread = _FeedSyncThread(self)
        self._sync_thread = thread
        self._sync_result_box = result_box
        thread.finished.connect(self._on_sync_thread_finished)
        thread.start()
        QTimer.singleShot(20000, self._on_sync_watchdog_timeout)

    def _on_sync_watchdog_timeout(self) -> None:
        if getattr(self, "_sync_in_flight", False):
            self._sync_in_flight = False
            self.sync_feeds_btn.setEnabled(True)
            self.sync_feeds_btn.setText("Sync Calendar & News")
            self.status_indicator.setText("Sync timed out (20s) - using cached DB events")

    def _on_sync_thread_finished(self) -> None:
        self._sync_in_flight = False
        self.sync_feeds_btn.setEnabled(True)
        self.sync_feeds_btn.setText("Sync Calendar & News")
        self.sync_feeds_btn.repaint()
        box = getattr(self, "_sync_result_box", {})
        if "error" in box:
            self.status_indicator.setText(f"Feed sync failed: {box['error'][:60]}")
            return
        payload = box.get("payload") or {}
        cal = payload.get("calendar") or {}
        news = payload.get("news") or {}
        cal_total = cal.get("total_fetched", 0)
        news_ins = news.get("inserted", 0)
        self.status_indicator.setText(f"Synced {cal_total} events, +{news_ins} headlines")
        # Automatically re-run live analysis for the active pair so the calendar table populates immediately
        if hasattr(self, "run_live_analysis"):
            self.run_live_analysis()


    def refresh_performance(self) -> None:
        worker = ApiWorker(self.api.get_performance_summary)
        worker.signals.finished.connect(self.signals_view.set_performance)
        self.thread_pool.start(worker)

    def update_signal_outcome(self, signal_id: int, outcome_status: str) -> None:
        self.status_indicator.setText(f"Updating signal #{signal_id} -> {outcome_status.upper()}...")
        worker = ApiWorker(self.api.update_signal_outcome, signal_id, outcome_status)
        worker.signals.finished.connect(self._on_outcome_updated)
        worker.signals.error.connect(
            lambda err: self.status_indicator.setText(f"Outcome update failed: {err}")
        )
        self.thread_pool.start(worker)

    def _on_outcome_updated(self, payload: dict[str, Any]) -> None:
        self.status_indicator.setText(
            f"Signal #{payload.get('id')} marked {str(payload.get('outcome_status', '')).upper()}"
        )
        self.refresh_signals()
        self.refresh_performance()

    def autofill_risk_calculator(self) -> None:
        if not self.latest_bundle:
            self.status_indicator.setText("Run an analysis first to auto-fill Risk Calculator.")
            return
        plan = self.latest_bundle.get("decision", {}).get("trade_plan", {})
        e_low = plan.get("entry_zone_low")
        e_high = plan.get("entry_zone_high")
        sl = plan.get("stop_loss")
        tp1 = plan.get("take_profit_1")
        if e_low is None or e_high is None or sl is None:
            self.status_indicator.setText("Active analysis has no actionable trade plan (NO TRADE).")
            return
        entry_mid = (float(e_low) + float(e_high)) / 2.0
        self.risk_view.apply_autofill(
            symbol=str(self.latest_bundle.get("symbol", "EURUSD")),
            entry=entry_mid,
            sl=float(sl),
            tp=float(tp1) if tp1 is not None else None,
        )
        self.status_indicator.setText("Risk Calculator auto-filled from active trade plan.")

    def trigger_position_size_calc(self, params: dict[str, Any]) -> None:
        self.status_indicator.setText(f"Calculating position size for {params['symbol']}...")
        worker = ApiWorker(self.api.calculate_position_size, **params)
        worker.signals.finished.connect(self._on_risk_calc_done)
        worker.signals.error.connect(self._on_risk_calc_error)
        self.thread_pool.start(worker)

    def _on_risk_calc_done(self, payload: dict[str, Any]) -> None:
        self.risk_view.set_result(payload)
        self.status_indicator.setText(
            f"Position Size: {payload['recommended_lots']:.2f} lots ({payload['symbol']})"
        )

    def _on_risk_calc_error(self, err: str) -> None:
        self.risk_view.set_error(err)
        self.status_indicator.setText("Position Size calculation failed")

    def trigger_test_email_alert(self) -> None:
        self.status_indicator.setText("Sending test alert email...")
        worker = ApiWorker(self.api.send_test_alert_email)
        worker.signals.finished.connect(self._on_test_email_done)
        worker.signals.error.connect(self._on_test_email_error)
        self.thread_pool.start(worker)

    def _on_test_email_done(self, payload: dict[str, Any]) -> None:
        status_str = str(payload.get("status", "unknown")).upper()
        detail = payload.get("detail") or payload.get("subject") or ""
        self.integrations_view.set_test_email_result(f"Status: {status_str} | {detail}")
        self.status_indicator.setText(f"Test Email: {status_str}")

    def _on_test_email_error(self, err: str) -> None:
        self.integrations_view.set_test_email_result(f"ERROR: {err}")
        self.status_indicator.setText("Test Email Failed")

    def refresh_signals(self) -> None:
        self.refresh_performance()
        worker = ApiWorker(self.api.list_signals, limit=50)
        worker.signals.finished.connect(
            lambda res: self.signals_view.populate(res.get("signals", []))
        )
        self.thread_pool.start(worker)

    def refresh_integrations(self) -> None:
        self.status_indicator.setText("Checking connections...")
        worker = ApiWorker(self.api.get_integrations_status)
        worker.signals.finished.connect(self._on_integrations_checked)
        worker.signals.error.connect(self._on_integrations_error)
        self.thread_pool.start(worker)

    def _on_integrations_checked(self, payload: dict[str, Any]) -> None:
        self.integrations_view.set_status_payload(payload)
        ts = str(payload.get("timestamp_utc", ""))[11:19]
        self.status_indicator.setText(f"Connections verified ({ts} UTC)")

    def _on_integrations_error(self, err: str) -> None:
        self.integrations_view.set_status_payload({"error": err})
        self.status_indicator.setText("Connection check failed")

    def send_chat_query(self, message: str) -> None:
        symbol = self.symbol_combo.currentText().strip().upper() or "EURUSD"
        context = None
        if self.latest_bundle:
            context = {
                "symbol": self.latest_bundle.get("symbol"),
                "timeframe": self.latest_bundle.get("timeframe"),
                "decision": self.latest_bundle.get("decision"),
                "technical": self.latest_bundle.get("technical"),
            }
        self.chat_view.send_btn.setEnabled(False)
        worker = ApiWorker(
            self.api.send_chat_message,
            message=message,
            symbol=symbol,
            context_snapshot=context,
        )
        worker.signals.finished.connect(self._on_chat_reply)
        worker.signals.error.connect(self._on_chat_error)
        self.thread_pool.start(worker)

    def _on_chat_reply(self, res: dict[str, Any]) -> None:
        self.chat_view.send_btn.setEnabled(True)
        self.chat_view.append_message("AI Analyst", res.get("answer", ""))

    def _on_chat_error(self, err_msg: str) -> None:
        self.chat_view.send_btn.setEnabled(True)
        self.chat_view.append_message("System Notice", f"Unable to reach AI service: {err_msg}")

    def closeEvent(self, event: Any) -> None:
        if self._backend_proc is not None:
            self._backend_proc.terminate()
        super().closeEvent(event)


    def _open_symbol_from_watchlist(self, symbol: str) -> None:
        self.symbol_combo.setCurrentText(symbol)
        self._switch_tab(0)

    def trigger_watchlist_scan(self, use_demo: bool = False) -> None:
        watchlist = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]
        timeframe = self.tf_combo.currentText().strip().upper() or "H1"
        self.status_indicator.setText(f"Scanning Watchlist ({timeframe})...")

        supplied_map = (
            {sym: _build_demo_candles(sym, count=1000) for sym in watchlist}
            if use_demo
            else None
        )
        worker = ApiWorker(
            self.api.scan_watchlist,
            symbols=watchlist,
            timeframe=timeframe,
            include_mtf=not use_demo,
            supplied_candles_by_symbol=supplied_map,
        )
        worker.signals.finished.connect(self._on_watchlist_scan_finished)
        worker.signals.error.connect(self._on_watchlist_scan_error)
        self.thread_pool.start(worker)

    def _on_watchlist_scan_finished(self, payload: dict[str, Any]) -> None:
        self.watchlist_view.set_scan_payload(payload)
        q_cnt = payload.get("qualified_count", 0)
        s_cnt = payload.get("scanned_count", 0)
        self.status_indicator.setText(f"Watchlist Scan Complete: {q_cnt}/{s_cnt} Qualified (>70%)")

    def _on_watchlist_scan_error(self, err: str) -> None:
        self.watchlist_view.set_scan_error(err)
        self.status_indicator.setText("Watchlist Scan Failed")


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_FINANCIAL_QSS)
    window = ForexAssistantMainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

