from collections.abc import Generator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging

logger = setup_logging()


class Base(DeclarativeBase):
    """Declarative base class for all SQLAlchemy ORM models."""
    pass


@lru_cache
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy engine configured for Neon PostgreSQL."""
    settings = get_settings()
    db_url = settings.database_url.get_secret_value()

    connect_args: dict[str, Any] = {}
    if db_url.startswith("postgresql+psycopg://"):
        connect_args["connect_timeout"] = 10

    return create_engine(
        db_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=300,
        pool_timeout=30,
        echo=False,
        connect_args=connect_args,
    )


def get_session_factory() -> sessionmaker[Session]:
    """Return a configured SQLAlchemy sessionmaker bound to the active engine."""
    return sessionmaker(
        bind=get_engine(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    session_local = get_session_factory()
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def check_database_health() -> dict[str, Any]:
    """Execute a lightweight SELECT 1 + version check against PostgreSQL."""
    try:
        engine = get_engine()
        with engine.connect() as conn:
            ping = conn.execute(text("SELECT 1")).scalar_one()
            pg_version = conn.execute(text("SELECT version()")).scalar_one()
        return {
            "status": "connected" if ping == 1 else "degraded",
            "database_version": str(pg_version).split(",")[0],
        }
    except SQLAlchemyError as exc:
        logger.error("Database health check failed: %s", exc.__class__.__name__)
        return {
            "status": "disconnected",
            "error_type": exc.__class__.__name__,
            "detail": "Unable to connect to PostgreSQL. Verify DATABASE_URL in .env.",
        }