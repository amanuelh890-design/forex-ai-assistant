from fastapi.testclient import TestClient

from backend.main import app


def test_liveness_endpoint():
    with TestClient(app) as client:
        response = client.get("/healthz")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["analysis_only"] is True
        assert data["auto_trading_enabled"] is False


def test_readiness_endpoint(monkeypatch):
    monkeypatch.setattr(
        "backend.api.routes_health.check_gemini_health",
        lambda: {
            "status": "connected",
            "configured_model": "gemini-4-hydrogen",
            "structured_output_verified": True,
            "analysis_only_acknowledged": True,
        },
    )
    with TestClient(app) as client:
        response = client.get("/readyz")
        assert response.status_code == 200
        data = response.json()
        assert data["analysis_only"] is True
        assert data["status"] == "ready"
        assert data["database"]["status"] == "connected"
        assert data["gemini"]["status"] == "connected"