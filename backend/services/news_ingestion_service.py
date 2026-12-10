from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
from typing import Any
import xml.etree.ElementTree as ET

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


def _fetch_single_feed(source_name: str, url: str, max_per_feed: int) -> tuple[str, list[dict[str, Any]], str | None]:
    try:
        with httpx.Client(timeout=httpx.Timeout(6.0, connect=4.0), follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
        root = ET.fromstring(resp.text)
        items = root.findall(".//item")[:max_per_feed]
        parsed: list[dict[str, Any]] = []
        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            summary = (item.findtext("description") or "").strip()[:1000]
            pub_raw = (item.findtext("pubDate") or "").strip()
            if not title:
                continue
            final_url = (link or f"urn:fx:{source_name}:{title}")[:500]
            url_hash = hashlib.sha256(final_url.encode("utf-8")).hexdigest()[:64]
            try:
                pub_dt = parsedate_to_datetime(pub_raw).astimezone(timezone.utc) if pub_raw else datetime.now(timezone.utc)
            except Exception:
                pub_dt = datetime.now(timezone.utc)
            currencies = _extract_currencies(f"{title} {summary}")
            parsed.append(
                {
                    "source": source_name,
                    "url_hash": url_hash,
                    "url": final_url,
                    "headline": title[:500],
                    "summary": summary or None,
                    "currencies_mentioned": currencies,
                    "published_at_utc": pub_dt,
                }
            )
        return source_name, parsed, None
    except Exception as exc:
        return source_name, [], f"{source_name}: {exc.__class__.__name__}"


class NewsIngestionService:
    """Fetches public FX RSS headlines concurrently and bulk-inserts into news_articles."""

    def sync_rss_feeds(self, db: Session, max_per_feed: int = 20) -> dict[str, Any]:
        errors: list[str] = []
        candidates: list[dict[str, Any]] = []

        with ThreadPoolExecutor(max_workers=len(DEFAULT_FX_RSS_FEEDS)) as pool:
            futures = [
                pool.submit(_fetch_single_feed, src, url, max_per_feed)
                for src, url in DEFAULT_FX_RSS_FEEDS
            ]
            for fut in futures:
                _, parsed, err = fut.result()
                if err:
                    errors.append(err)
                candidates.extend(parsed)

        if not candidates:
            return {"inserted": 0, "errors": errors}

        hashes = [c["url_hash"] for c in candidates]
        existing_hashes = set(
            db.execute(select(NewsArticle.url_hash).where(NewsArticle.url_hash.in_(hashes))).scalars()
        )

        inserted = 0
        seen: set[str] = set()
        for c in candidates:
            h = c["url_hash"]
            if h in existing_hashes or h in seen:
                continue
            seen.add(h)
            db.add(NewsArticle(**c))
            inserted += 1

        db.commit()
        return {"inserted": inserted, "errors": errors}