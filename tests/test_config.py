import logging

import pytest
from pydantic import ValidationError

from backend.core.config import Settings
from backend.core.logging_config import SecretRedactingFilter


def test_auto_trading_cannot_be_enabled():
    with pytest.raises(ValidationError, match="Automatic trade execution is permanently disabled"):
        Settings(enable_auto_trading=True)


def test_neon_url_normalization_and_secret_masking():
    cfg = Settings(
        database_url="postgresql://myuser:supersecretpass@ep-cool-pooler.neon.tech/neondb?sslmode=require",
        gemini_api_key="AIzaSyDummySecretKeyForTesting12345",
    )
    assert cfg.database_url.get_secret_value().startswith("postgresql+psycopg://")
    rendered = repr(cfg)
    assert "supersecretpass" not in rendered
    assert "AIzaSyDummySecretKeyForTesting12345" not in rendered


def test_log_filter_redacts_secrets():
    flt = SecretRedactingFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=1,
        msg="Connecting to postgresql+psycopg://admin:TopSecret99@host/db with AIzaSyTestKey123456789012345",
        args=(),
        exc_info=None,
    )
    flt.filter(record)
    assert "TopSecret99" not in record.msg
    assert "AIzaSyTestKey123456789012345" not in record.msg
    assert "***REDACTED***" in record.msg