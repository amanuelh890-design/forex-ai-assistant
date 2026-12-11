import os
from pathlib import Path
import sqlite3
import tempfile

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="forex_ai_pytest_"))
_TEST_DB_PATH = _TEST_DB_DIR / "pytest_isolated.db"
_SQLITE_URL = f"sqlite:///{_TEST_DB_PATH.as_posix()}"

os.environ["DATABASE_URL"] = _SQLITE_URL
os.environ["DATABASE_URL_POOLED"] = _SQLITE_URL


@event.listens_for(Engine, "connect")
def _register_sqlite_pg_compat(dbapi_connection, _connection_record) -> None:
    """Provide PostgreSQL-compatible version() function when pytest runs against SQLite."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        dbapi_connection.create_function("version", 0, lambda: "PostgreSQL 16 (SQLite pytest-isolated)")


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
def _clean_sqlite_tables():
    """Reset isolated SQLite schema before every test so live Neon data never leaks in."""
    from backend.db.models import Base
    from backend.db.session import get_db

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