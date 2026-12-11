from fastapi.testclient import TestClient

from backend.engines.risk_calculator import calculate_position_size
from backend.main import app


def test_risk_calculator_deterministic_math_eurusd_usdjpy_xauusd():
    # EURUSD: $10,000 * 1% = $100 risk, 40 pips SL ($400/lot) -> 0.25 standard lots
    eur = calculate_position_size(
        symbol="EURUSD",
        account_balance=10000.0,
        risk_percent=1.0,
        entry_price=1.0850,
        stop_loss=1.0810,
        take_profit=1.0930,
    )
    assert eur["direction"] == "BUY"
    assert eur["risk_amount_usd"] == 100.0
    assert eur["stop_distance_pips"] == 40.0
    assert eur["recommended_lots"] == 0.25
    assert eur["risk_reward_ratio"] == 2.0
    assert eur["potential_profit_usd"] == 200.0
    assert eur["warnings"] == []

    # XAUUSD: $10,000 * 1% = $100 risk, $5.00 SL ($500/lot at 100 oz) -> 0.20 standard lots
    xau = calculate_position_size(
        symbol="XAUUSD",
        account_balance=10000.0,
        risk_percent=1.0,
        entry_price=2650.0,
        stop_loss=2655.0,
        take_profit=2640.0,
    )
    assert xau["direction"] == "SELL"
    assert xau["recommended_lots"] == 0.20
    assert xau["risk_reward_ratio"] == 2.0

    # USDJPY: verifies JPY-to-USD conversion at entry price
    jpy = calculate_position_size(
        symbol="USDJPY",
        account_balance=10000.0,
        risk_percent=1.0,
        entry_price=150.00,
        stop_loss=149.50,
    )
    assert jpy["direction"] == "BUY"
    assert jpy["stop_distance_pips"] == 50.0
    assert jpy["recommended_lots"] == 0.30


def test_position_size_api_endpoint_and_validation():
    with TestClient(app) as client:
        ok = client.post(
            "/api/v1/analysis/position-size",
            json={
                "symbol": "EUR/USD",
                "account_balance": 10000.0,
                "risk_percent": 3.0,
                "entry_price": 1.0850,
                "stop_loss": 1.0810,
                "take_profit": 1.0930,
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["symbol"] == "EURUSD"
        assert body["recommended_lots"] == 0.75
        assert len(body["warnings"]) == 1  # > 2.0% institutional risk warning

        bad = client.post(
            "/api/v1/analysis/position-size",
            json={
                "symbol": "EURUSD",
                "account_balance": 10000.0,
                "risk_percent": 1.0,
                "entry_price": 1.0850,
                "stop_loss": 1.0850,
            },
        )
        assert bad.status_code == 422
