from types import SimpleNamespace

from pydantic import SecretStr

from backend.core.config import get_settings
from backend.services.gemini_client import (
    GeminiPingResponse,
    check_gemini_health,
    get_gemini_client,
)


def test_gemini_health_check_unconfigured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr(""))
    get_gemini_client.cache_clear()

    result = check_gemini_health()
    assert result["status"] == "unconfigured"
    get_gemini_client.cache_clear()


def test_gemini_health_check_connected_mock(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("AIzaSyMockedKeyForUnitTesting12345"))
    get_gemini_client.cache_clear()

    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(
                parsed=GeminiPingResponse(
                    status="ok",
                    active_model=settings.gemini_model,
                    analysis_only_acknowledged=True,
                )
            )

    monkeypatch.setattr(
        "backend.services.gemini_client.get_gemini_client",
        lambda: SimpleNamespace(models=FakeModels()),
    )

    result = check_gemini_health()
    assert result["status"] == "connected"
    assert result["structured_output_verified"] is True
    assert result["analysis_only_acknowledged"] is True
    get_gemini_client.cache_clear()