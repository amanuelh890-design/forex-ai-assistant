from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.routes_analysis import router as analysis_router
from backend.api.routes_health import router as health_router
from backend.api.routes_integrations import router as integrations_router
from backend.api.routes_webhooks import router as webhooks_router
from backend.core.config import get_settings
from backend.core.logging_config import setup_logging
from backend.db.session import get_engine

settings = get_settings()
logger = setup_logging(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup and shutdown lifecycle cleanly."""
    logger.info(
        "Starting %s (env=%s, analysis_only=True)",
        settings.app_name,
        settings.app_env,
    )
    yield
    logger.info("Shutting down %s and disposing database pool...", settings.app_name)
    get_engine().dispose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Analysis-Only Professional Forex AI Assistant Backend",
    lifespan=lifespan,
    docs_url="/docs" if settings.app_env == "development" else None,
    redoc_url="/redoc" if settings.app_env == "development" else None,
    openapi_url="/openapi.json" if settings.app_env == "development" else None,
)

app.include_router(health_router)
app.include_router(webhooks_router)
app.include_router(integrations_router)
app.include_router(analysis_router)