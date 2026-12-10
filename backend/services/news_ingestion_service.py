import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models import NewsArticle

DEFAULT_FX_RSS_FEEDS = (
    ("FXStreet", "https://www.fxstreet.com/rss/news"),
    ("ForexLive", "https://www.forexlive.com/feed/news"),
)

CURRENCY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "USD": ("usd", "fed", "fomc", "powell", "u.s.", "us ", "dollar", "nonfarm", "nfp", "cpi"),
    "EUR": ("eur", "ecb", "lagarde", "eurozone", "euro ", "german", "bundesbank"),
    "GBP": ("gbp", "boe", "bailey", "uk ", "britain", "sterling", "pound"),
    "JPY": ("jpy", "boj", "ueda", "japan", "yen"),
    "CHF": ("chf", "snb", "swiss", "franc"),
    "CAD": ("cad", "boc", "macklem", "canada", "loonie"),
    "AUD": ("aud", "rba", "bullock", "australia", "aussie"),
    "NZD": ("nzd", "rbnz", "new zealand", "kiwi"),
    "XAU": ("gold", "xau", "bullion"),
}


def _extract_currencies(text: str) -> list[str]:
    lowered = text.lower()
    matched = [ccy for ccy, kws in CURRENCY_KEYWORDS.items() if any(kw in lowered for kw in kws)]
    return matched or ["USD"]


class NewsIngestionService:
    """Fetches public FX RSS headlines and persists deduplicated records into Neon PostgreSQL."""

    def sync_rss_feeds(self, db: Session, max_per_feed: int = 20) -> dict[str, Any]:
        inserted = 0
        errors: list[str] = []

        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            for source_name, url in DEFAULT_FX_RSS_FEEDS:
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    root = ET.fromstring(resp.text)
                    items = root.findall(".//item")[:max_per_feed]

                    for item in items:
                        title = (item.findtext("title") or "").strip()
                        link = (item.findtext("link") or "").strip()
                        summary = (item.findtext("description") or "").strip()[:1000]
                        pub_raw = (item.findtext("pubDate") or "").strip()
                        if not title:
                            continue

                        ext_hash = hashlib.sha256(f"{source_name}:{link or title}".encode("utf-8")).hexdigest()[:48]
                        exists = db.execute(
                            select(NewsArticle.id).where(NewsArticle.external_id == ext_hash)
                        ).scalar_one_or_none()
                        if exists is not None:
                            continue

                        try:
                            pub_dt = parsedate_to_datetime(pub_raw).astimezone(timezone.utc) if pub_raw else datetime.now(timezone.utc)
                        except Exception:
                            pub_dt = datetime.now(timezone.utc)

                        currencies = _extract_currencies(f"{title} {summary}")
                        article = NewsArticle(
                            external_id=ext_hash,
                            source=source_name,
                            title=title[:500],
                            summary=summary or None,
                            url=link[:500] if link else None,
                            currencies_json=currencies,
                            published_at_utc=pub_dt,
                        )
                        db.add(article)
                        inserted += 1
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    errors.append(f"{source_name}: {exc.__class__.__name__}")

        return {"inserted": inserted, "errors": errors}