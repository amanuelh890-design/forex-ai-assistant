from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.logging_config import setup_logging
from backend.db.models import ForexSymbol, SentimentAnalysis
from backend.services.normalizer import normalize_symbol

logger = setup_logging()


class MyfxbookService:
    """Client for the official Myfxbook REST API (Community Outlook & Account Stats)."""

    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.myfxbook_base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def is_configured(self) -> bool:
        email = self.settings.myfxbook_email.get_secret_value().strip()
        password = self.settings.myfxbook_password.get_secret_value().strip()
        return bool(email and password)

    def _login(self, client: httpx.Client) -> str:
        """Authenticate against /login.json and return a session token."""
        email = self.settings.myfxbook_email.get_secret_value().strip()
        password = self.settings.myfxbook_password.get_secret_value().strip()
        if not email or not password:
            raise ValueError("MYFXBOOK_EMAIL and MYFXBOOK_PASSWORD are not configured.")

        resp = client.get(
            f"{self.base_url}/login.json",
            params={"email": email, "password": password},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"Myfxbook login rejected: {data.get('message', 'unknown error')}")
        session_token = str(data.get("session", "")).strip()
        if not session_token:
            raise RuntimeError("Myfxbook login returned an empty session token.")
        return session_token

    def _logout(self, client: httpx.Client, session_token: str) -> None:
        """Best-effort session cleanup via /logout.json."""
        try:
            client.get(
                f"{self.base_url}/logout.json",
                params={"session": session_token},
            )
        except Exception:
            logger.debug("Myfxbook logout call skipped or failed during cleanup.")

    def fetch_community_outlook(self, target_symbol: str | None = None) -> dict[str, Any]:
        """
        Retrieve retail long/short positioning from Myfxbook Community Outlook.
        Never fabricates positioning data if credentials are missing or API fails.
        """
        if not self.is_configured():
            return {
                "status": "unconfigured",
                "source": "myfxbook",
                "detail": "Myfxbook credentials are not configured in .env.",
                "symbols": [],
            }

        canonical_filter = normalize_symbol(target_symbol) if target_symbol else None
        now_utc = datetime.now(timezone.utc)

        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                session_token = self._login(client)
                try:
                    resp = client.get(
                        f"{self.base_url}/get-community-outlook.json",
                        params={"session": session_token},
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                finally:
                    self._logout(client, session_token)

            if payload.get("error"):
                return {
                    "status": "api_error",
                    "source": "myfxbook",
                    "detail": payload.get("message", "Myfxbook API returned an error."),
                    "symbols": [],
                }

            normalized_items: list[dict[str, Any]] = []
            for item in payload.get("symbols", []):
                raw_name = str(item.get("name", ""))
                try:
                    sym = normalize_symbol(raw_name)
                except ValueError:
                    continue

                if canonical_filter and sym != canonical_filter:
                    continue

                long_pct = Decimal(str(item.get("longPercentage", 0)))
                short_pct = Decimal(str(item.get("shortPercentage", 0)))

                normalized_items.append(
                    {
                        "symbol": sym,
                        "long_percentage": long_pct,
                        "short_percentage": short_pct,
                        "long_volume": Decimal(str(item.get("longVolume", 0))),
                        "short_volume": Decimal(str(item.get("shortVolume", 0))),
                        "long_positions": int(item.get("longPositions", 0)),
                        "short_positions": int(item.get("shortPositions", 0)),
                        "total_positions": int(item.get("totalPositions", 0)),
                        "avg_short_price": Decimal(str(item.get("avgShortPrice", 0))),
                        "avg_long_price": Decimal(str(item.get("avgLongPrice", 0))),
                    }
                )

            return {
                "status": "ok",
                "source": "myfxbook",
                "fetched_at_utc": now_utc,
                "count": len(normalized_items),
                "symbols": normalized_items,
            }
        except Exception as exc:
            logger.error("Myfxbook Community Outlook fetch failed: %s", exc.__class__.__name__)
            return {
                "status": "error",
                "source": "myfxbook",
                "error_type": exc.__class__.__name__,
                "symbols": [],
            }

    def fetch_my_accounts(self) -> dict[str, Any]:
        """Retrieve read-only account statistics and performance metrics from Myfxbook."""
        if not self.is_configured():
            return {
                "status": "unconfigured",
                "source": "myfxbook",
                "detail": "Myfxbook credentials are not configured in .env.",
                "accounts": [],
            }

        now_utc = datetime.now(timezone.utc)
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                session_token = self._login(client)
                try:
                    resp = client.get(
                        f"{self.base_url}/get-my-accounts.json",
                        params={"session": session_token},
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                finally:
                    self._logout(client, session_token)

            if payload.get("error"):
                return {
                    "status": "api_error",
                    "source": "myfxbook",
                    "detail": payload.get("message", "Myfxbook API returned an error."),
                    "accounts": [],
                }

            accounts: list[dict[str, Any]] = []
            for acct in payload.get("accounts", []):
                server_info = acct.get("server") or {}
                accounts.append(
                    {
                        "account_id": str(acct.get("id", "")),
                        "name": str(acct.get("name", "")),
                        "broker": str(server_info.get("name", "")),
                        "currency": str(acct.get("currency", "USD")),
                        "balance": Decimal(str(acct.get("balance", 0))),
                        "equity": Decimal(str(acct.get("equity", 0))),
                        "gain_pct": Decimal(str(acct.get("gain", 0))),
                        "daily_gain_pct": Decimal(str(acct.get("daily", 0))),
                        "monthly_gain_pct": Decimal(str(acct.get("monthly", 0))),
                        "drawdown_pct": Decimal(str(acct.get("drawdown", 0))),
                        "profit": Decimal(str(acct.get("profit", 0))),
                        "pips": Decimal(str(acct.get("pips", 0))),
                        "is_demo": bool(acct.get("demo", True)),
                    }
                )

            return {
                "status": "ok",
                "source": "myfxbook",
                "fetched_at_utc": now_utc,
                "count": len(accounts),
                "accounts": accounts,
            }
        except Exception as exc:
            logger.error("Myfxbook account stats fetch failed: %s", exc.__class__.__name__)
            return {
                "status": "error",
                "source": "myfxbook",
                "error_type": exc.__class__.__name__,
                "accounts": [],
            }

    def persist_outlook_snapshot(
        self,
        db: Session,
        outlook_item: dict[str, Any],
        fetched_at_utc: datetime,
    ) -> SentimentAnalysis | None:
        """Persist a verified Myfxbook Community Outlook snapshot if the symbol exists in DB."""
        sym_row = db.execute(
            select(ForexSymbol).where(ForexSymbol.symbol == outlook_item["symbol"])
        ).scalar_one_or_none()
        if sym_row is None:
            return None

        long_pct = Decimal(str(outlook_item["long_percentage"]))
        short_pct = Decimal(str(outlook_item["short_percentage"]))

        if short_pct >= Decimal("65.0"):
            classification = "bullish"
        elif long_pct >= Decimal("65.0"):
            classification = "bearish"
        else:
            classification = "neutral"

        record = SentimentAnalysis(
            symbol_id=sym_row.id,
            classification=classification,
            retail_long_pct=long_pct,
            retail_short_pct=short_pct,
            institutional_bias=None,
            news_sentiment_score=None,
            sources_metadata={
                "provider": "myfxbook_community_outlook",
                "long_positions": outlook_item.get("long_positions"),
                "short_positions": outlook_item.get("short_positions"),
                "total_positions": outlook_item.get("total_positions"),
                "note": "Retail crowd positioning only; distinct from institutional positioning.",
            },
            data_timestamp_utc=fetched_at_utc,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record