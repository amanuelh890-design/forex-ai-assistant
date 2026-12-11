import os
from pathlib import Path
import tempfile

from dotenv import load_dotenv
import pytest

load_dotenv(override=False)
_ORIGINAL_DB_URL = os.environ.get("DATABASE_URL")
_ORIGINAL_DB_POOLED = os.environ.get("DATABASE_URL_POOLED")

_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="forex_ai_pytest_"))
_TEST_DB_PATH = _TEST_DB_DIR / "pytest_isolated.db"
_SQLITE_URL = f"sqlite:///{_TEST_DB_PATH.as_posix()}"

os.environ["DATABASE_URL"] = _SQLITE_URL
os.environ["DATABASE_URL_POOLED"] = _SQLITE_URL


def _clear_all_caches() -> None:
    import backend.core.config as cfg_mod
    import backend.db.session as session_mod

    for mod in (cfg_mod, session_mod):
        for name in dir(mod):
            obj = getattr(mod, name, None)
            if hasattr(obj, "cache_clear"):
                try:
                    obj.cache_clear()
                except Exception:
                    pass
            if hasattr(obj, "dispose"):
                try:
                    obj.dispose()
                except Exception:
                    pass


_clear_all_caches()


@pytest.fixture(autouse=True)
def _route_db_per_test(request):
    """Use real Neon PostgreSQL for DB/health checks, and isolated SQLite for all other tests."""
    from backend.db.models import Base
    from backend.db.session import get_db

    health_tests = {
        "test_database_health_check_structure",
        "test_readiness_endpoint",
        "test_integrations_status_endpoint",
    }

    if request.node.name in health_tests and _ORIGINAL_DB_URL:
        os.environ["DATABASE_URL"] = _ORIGINAL_DB_URL
        if _ORIGINAL_DB_POOLED:
            os.environ["DATABASE_URL_POOLED"] = _ORIGINAL_DB_POOLED
        _clear_all_caches()
        yield
        os.environ["DATABASE_URL"] = _SQLITE_URL
        os.environ["DATABASE_URL_POOLED"] = _SQLITE_URL
        _clear_all_caches()
        return

    os.environ["DATABASE_URL"] = _SQLITE_URL
    os.environ["DATABASE_URL_POOLED"] = _SQLITE_URL
    _clear_all_caches()

    gen = get_db()
    db = next(gen)
    try:
        bind = db.get_bind()
        if str(bind.url).startswith("sqlite"):
            Base.metadata.drop_all(bind=bind)
            Base.metadata.create_all(bind=bind)
    finally:
        gen.close()
    yield