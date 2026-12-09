from decimal import Decimal
import httpx
from pydantic import SecretStr

from backend.services.myfxbook_service import MyfxbookService


def test_myfxbook_unconfigured_does_not_fabricate_data(monkeypatch):
    service = MyfxbookService()
    monkeypatch.setattr(service.settings, "myfxbook_email", SecretStr(""))
    monkeypatch.setattr(service.settings, "myfxbook_password", SecretStr(""))

    outlook = service.fetch_community_outlook("EURUSD")
    assert outlook["status"] == "unconfigured"
    assert outlook["symbols"] == []

    accounts = service.fetch_my_accounts()
    assert accounts["status"] == "unconfigured"
    assert accounts["accounts"] == []


def test_myfxbook_outlook_and_accounts_parsing(monkeypatch):
    service = MyfxbookService()
    monkeypatch.setattr(service.settings, "myfxbook_email", SecretStr("trader@example.com"))
    monkeypatch.setattr(service.settings, "myfxbook_password", SecretStr("secret123"))

    called_endpoints: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        called_endpoints.append(path)
        if path.endswith("/login.json"):
            return httpx.Response(200, json={"error": False, "session": "MOCK_SESSION_TOKEN"})
        if path.endswith("/get-community-outlook.json"):
            return httpx.Response(
                200,
                json={
                    "error": False,
                    "symbols": [
                        {
                            "name": "EUR/USD",
                            "shortPercentage": 68.5,
                            "longPercentage": 31.5,
                            "shortVolume": 12450.5,
                            "longVolume": 5720.0,
                            "shortPositions": 8420,
                            "longPositions": 3910,
                            "totalPositions": 12330,
                            "avgShortPrice": 1.0810,
                            "avgLongPrice": 1.0920,
                        }
                    ],
                },
            )
        if path.endswith("/get-my-accounts.json"):
            return httpx.Response(
                200,
                json={
                    "error": False,
                    "accounts": [
                        {
                            "id": 998877,
                            "name": "FX Analysis Demo",
                            "server": {"name": "ICMarkets-Demo"},
                            "currency": "USD",
                            "balance": 10500.25,
                            "equity": 10620.80,
                            "gain": 5.0,
                            "daily": 0.25,
                            "monthly": 2.10,
                            "drawdown": 1.85,
                            "profit": 500.25,
                            "pips": 142.3,
                            "demo": True,
                        }
                    ],
                },
            )
        if path.endswith("/logout.json"):
            return httpx.Response(200, json={"error": False})
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    orig_client = httpx.Client

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched_client)

    outlook = service.fetch_community_outlook("EURUSD")
    assert outlook["status"] == "ok"
    assert outlook["count"] == 1
    assert outlook["symbols"][0]["symbol"] == "EURUSD"
    assert outlook["symbols"][0]["short_percentage"] == Decimal("68.5")
    assert "/api/logout.json" in called_endpoints

    accts = service.fetch_my_accounts()
    assert accts["status"] == "ok"
    assert accts["count"] == 1
    assert accts["accounts"][0]["broker"] == "ICMarkets-Demo"
    assert accts["accounts"][0]["balance"] == Decimal("10500.25")