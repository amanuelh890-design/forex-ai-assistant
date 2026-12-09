from backend.core.config import get_settings
from backend.db.session import check_database_health, get_engine


def test_engine_pool_configuration():
    engine = get_engine()
    assert engine.pool._pre_ping is True


def test_database_health_check_structure():
    settings = get_settings()
    raw_url = settings.database_url.get_secret_value()
    result = check_database_health()

    assert "status" in result
    if "ep-example.us-east-2.aws.neon.tech" in raw_url:
        assert result["status"] == "disconnected"
    else:
        assert result["status"] == "connected"
        assert "PostgreSQL" in result["database_version"]