from backend.core.config import get_settings
from backend.services.gemini_client import check_gemini_health


def test_gemini_health_check():
    settings = get_settings()
    raw_key = settings.gemini_api_key.get_secret_value().strip()
    result = check_gemini_health()

    assert "status" in result
    if not raw_key or raw_key == "your_gemini_api_key_here":
        assert result["status"] == "unconfigured"
    else:
        assert result["status"] == "connected"
        assert result["structured_output_verified"] is True
        assert result["analysis_only_acknowledged"] is True