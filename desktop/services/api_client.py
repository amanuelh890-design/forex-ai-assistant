from typing import Any, Callable

import httpx
from PySide6.QtCore import QObject, QRunnable, Signal, Slot


class BackendApiClient:
    """HTTP client communicating with the local FastAPI Forex AI Assistant backend."""

    def __init__(self, base_url: str = "http://127.0.0.1:8000", timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def get_health(self) -> dict[str, Any]:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{self.base_url}/healthz")
            resp.raise_for_status()
            return resp.json()

    def get_integrations_status(self) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/integrations/status")
            resp.raise_for_status()
            return resp.json()

    def run_analysis(
        self,
        symbol: str,
        timeframe: str,
        include_mtf: bool = True,
        supplied_candles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbol": symbol,
            "timeframe": timeframe,
            "include_mtf": include_mtf,
        }
        if supplied_candles:
            payload["supplied_candles"] = supplied_candles

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/api/v1/analysis/run", json=payload)
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()

    def list_signals(self, limit: int = 50) -> dict[str, Any]:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/analysis/signals", params={"limit": limit})
            resp.raise_for_status()
            return resp.json()

    def send_chat_message(
        self,
        message: str,
        symbol: str | None = None,
        context_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"message": message}
        if symbol:
            payload["symbol"] = symbol
        if context_snapshot:
            payload["context_snapshot"] = context_snapshot

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/api/v1/chat", json=payload)
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()


    def sync_feeds(self) -> dict[str, Any]:
        with httpx.Client(timeout=httpx.Timeout(25.0, connect=5.0)) as client:
            resp = client.post(f"{self.base_url}/api/v1/analysis/sync-feeds")
            resp.raise_for_status()
            return resp.json()

    def scan_watchlist(
        self,
        symbols: list[str] | None = None,
        timeframe: str = "H1",
        include_mtf: bool = True,
        supplied_candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbols": symbols or ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"],
            "timeframe": timeframe,
            "include_mtf": include_mtf,
        }
        if supplied_candles_by_symbol:
            payload["supplied_candles_by_symbol"] = supplied_candles_by_symbol

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/api/v1/analysis/scan", json=payload)
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()

    def update_signal_outcome(self, signal_id: int, outcome_status: str) -> dict[str, Any]:
        with httpx.Client(timeout=10.0) as client:
            resp = client.patch(
                f"{self.base_url}/api/v1/analysis/signals/{signal_id}/outcome",
                json={"outcome_status": outcome_status},
            )
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()

    def get_performance_summary(self) -> dict[str, Any]:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/analysis/performance")
            resp.raise_for_status()
            return resp.json()

    def calculate_position_size(
        self,
        symbol: str,
        account_balance: float,
        risk_percent: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "symbol": symbol,
            "account_balance": account_balance,
            "risk_percent": risk_percent,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
        }
        if take_profit is not None and take_profit > 0:
            payload["take_profit"] = take_profit
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{self.base_url}/api/v1/analysis/position-size", json=payload)
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()

    def send_test_alert_email(self) -> dict[str, Any]:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(f"{self.base_url}/api/v1/analysis/alerts/test")
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
            return resp.json()

class WorkerSignals(QObject):
    finished = Signal(object)
    error = Signal(str)


class ApiWorker(QRunnable):
    """Executes a callable in QThreadPool and emits results back to the GUI thread."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(str(exc))


