from decimal import Decimal

import pytest

from backend.services.mt5_service import MT5ReadOnlyService
from backend.services.normalizer import (
    infer_pip_size,
    normalize_symbol,
    normalize_timeframe,
    split_currency_pair,
)


def test_symbol_and_timeframe_normalization():
    assert normalize_symbol("EUR/USD") == "EURUSD"
    assert normalize_symbol("gbpusd.raw") == "GBPUSD"
    assert normalize_symbol("USDJPYm") == "USDJPY"
    assert split_currency_pair("EURUSD") == ("EUR", "USD")
    assert infer_pip_size("USDJPY") == Decimal("0.010000")
    assert infer_pip_size("EURUSD") == Decimal("0.000100")

    assert normalize_timeframe("60") == "H1"
    assert normalize_timeframe("4h") == "H4"
    assert normalize_timeframe("Daily") == "D1"
    assert normalize_timeframe("MN1") == "MN1"

    with pytest.raises(ValueError):
        normalize_symbol("12")
    with pytest.raises(ValueError):
        normalize_timeframe("H3")


def test_mt5_service_is_strictly_read_only():
    service = MT5ReadOnlyService()
    forbidden_attrs = ("order_send", "place_order", "close_position", "modify_order")
    for attr in forbidden_attrs:
        assert not hasattr(service, attr)

    status = service.get_status()
    assert status["read_only"] is True
    assert status["order_execution_enabled"] is False
    assert status["status"] in ("connected", "terminal_unavailable")