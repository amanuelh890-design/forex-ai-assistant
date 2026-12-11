from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import delete

from backend.db.models import ForexSymbol, TradingSignal
from backend.db.session import get_session_factory
from backend.main import app


def test_signal_outcome_update_and_performance_metrics():
    session_factory = get_session_factory()
    created_ids: list[int] = []

    with session_factory() as db:
        sym = db.query(ForexSymbol).filter(ForexSymbol.symbol == "EURUSD").first()
        if sym is None:
            sym = ForexSymbol(
                symbol="EURUSD",
                base_currency="EUR",
                quote_currency="USD",
                pip_size=Decimal("0.0001"),
                digits=5,
            )
            db.add(sym)
            db.flush()

        s1 = TradingSignal(
            symbol_id=sym.id,
            timeframe="H1",
            decision="BUY BIAS",
            risk_reward_ratio=Decimal("2.00"),
            confidence_score=Decimal("78.50"),
            invalidation_criteria="Close below 1.0800",
            rationale_json={},
            outcome_status="pending",
        )
        s2 = TradingSignal(
            symbol_id=sym.id,
            timeframe="H1",
            decision="SELL BIAS",
            risk_reward_ratio=Decimal("1.80"),
            confidence_score=Decimal("74.00"),
            invalidation_criteria="Close above 1.0920",
            rationale_json={},
            outcome_status="pending",
        )
        db.add_all([s1, s2])
        db.commit()
        created_ids = [s1.id, s2.id]

    try:
        with TestClient(app) as client:
            # Invalid status rejected with 422
            bad_resp = client.patch(
                f"/api/v1/analysis/signals/{created_ids[0]}/outcome",
                json={"outcome_status": "invalid_state"},
            )
            assert bad_resp.status_code == 422

            # Missing signal rejected with 404
            missing_resp = client.patch(
                "/api/v1/analysis/signals/9999999/outcome",
                json={"outcome_status": "win"},
            )
            assert missing_resp.status_code == 404

            # Mark s1 WIN (+2.0R) and s2 LOSS (-1.0R)
            r1 = client.patch(
                f"/api/v1/analysis/signals/{created_ids[0]}/outcome",
                json={"outcome_status": "win"},
            )
            assert r1.status_code == 200
            assert r1.json()["outcome_status"] == "win"

            r2 = client.patch(
                f"/api/v1/analysis/signals/{created_ids[1]}/outcome",
                json={"outcome_status": "loss"},
            )
            assert r2.status_code == 200
            assert r2.json()["outcome_status"] == "loss"

            perf_resp = client.get("/api/v1/analysis/performance")
            assert perf_resp.status_code == 200
            perf = perf_resp.json()
            assert perf["wins"] >= 1
            assert perf["losses"] >= 1
            assert perf["closed_trades"] >= 2
            assert perf["avg_risk_reward"] > 0.0
    finally:
        with session_factory() as db:
            db.execute(delete(TradingSignal).where(TradingSignal.id.in_(created_ids)))
            db.commit()
