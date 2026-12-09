import time
from functools import lru_cache
from typing import Any, cast

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging

logger = setup_logging()

TRANSIENT_HTTP_CODES = {429, 500, 502, 503, 504}


class GeminiPingResponse(BaseModel):
    """Structured schema used to verify SDK JSON parsing."""

    status: str
    active_model: str
    analysis_only_acknowledged: bool


@lru_cache
def get_gemini_client() -> genai.Client:
    """Create and cache the official Google Gen AI SDK client."""
    settings = get_settings()
    api_key = settings.gemini_api_key.get_secret_value().strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError("GEMINI_API_KEY is not configured in .env.")
    return genai.Client(api_key=api_key)


def check_gemini_health(max_retries: int = 3) -> dict[str, Any]:
    """Verify Gemini API key and structured response generation with retry on 429/503."""
    settings = get_settings()
    try:
        client = get_gemini_client()
    except ValueError as exc:
        return {
            "status": "unconfigured",
            "configured_model": settings.gemini_model,
            "detail": str(exc),
        }

    last_error_code: int | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=(
                    "Confirm connection for the Forex AI Assistant. "
                    "Acknowledge that this system is strictly analysis-only."
                ),
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=GeminiPingResponse,
                ),
            )
            parsed = cast(GeminiPingResponse | None, response.parsed)
            return {
                "status": "connected",
                "configured_model": settings.gemini_model,
                "structured_output_verified": parsed is not None,
                "analysis_only_acknowledged": (
                    parsed.analysis_only_acknowledged if parsed else False
                ),
            }
        except genai_errors.APIError as exc:
            last_error_code = exc.code
            if exc.code in TRANSIENT_HTTP_CODES and attempt < max_retries:
                backoff_seconds = 2 ** (attempt - 1)
                logger.warning(
                    "Transient Gemini API error (code=%s) on attempt %d/%d; retrying in %ds...",
                    exc.code,
                    attempt,
                    max_retries,
                    backoff_seconds,
                )
                time.sleep(backoff_seconds)
                continue

            logger.error("Gemini API error during health check (code=%s)", exc.code)
            return {
                "status": "error",
                "configured_model": settings.gemini_model,
                "error_code": exc.code,
                "detail": "Gemini API rejected or could not serve the request.",
            }
        except Exception as exc:
            logger.error(
                "Unexpected Gemini health check failure: %s", exc.__class__.__name__
            )
            return {
                "status": "error",
                "configured_model": settings.gemini_model,
                "error_type": exc.__class__.__name__,
            }

    return {
        "status": "error",
        "configured_model": settings.gemini_model,
        "error_code": last_error_code,
        "detail": "Gemini API unavailable after retries.",
    }