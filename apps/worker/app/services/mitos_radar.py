"""
MITOS Radar — National Registry of Procedures API
====================================================
Monitors changes in public service protocols and required documentation.
API: https://www.mitos.gov.gr/ (public government API)

The MITOS platform provides information about:
- Public administrative procedures
- Required documents for each procedure
- Processing times
- Legal framework

Usage:
  python -m app.services.mitos_radar
  Or triggered via /radar/mitos/trigger
"""

import asyncio
import hashlib
import logging
import os
from datetime import datetime, timezone
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.db.models import Article, ArticleSource, ArticleStatus, ArticlePriority

logger = logging.getLogger("graccount.radar.mitos")

# MITOS API/Website configuration
MITOS_BASE_URL = os.getenv("MITOS_URL", "https://www.mitos.gov.gr")
# Using search endpoint to find updates (as MITOS doesn't have a public RSS)
MITOS_SEARCH_URL = f"{MITOS_BASE_URL}/wp-json/wp/v2/posts"
FETCH_INTERVAL_SECONDS = 30 * 60  # 30 minutes
USER_AGENT = "Graccount-MITOS-Radar/1.0 (+https://graccount.gr)"

# Keywords to filter for accounting-relevant content
ACCOUNTING_KEYWORDS = [
    "φορολογία", "ΦΠΑ", "ΕΝΦΙΑ", "φορολογική", "ασφαλιστικό", 
    "εργασία", "μισθός", "απασχόληση", "επιχείρηση", 
    "εγκύκλιος", "νόμος", "υπουργική", "απόφαση",
    "προθεσμία", "υποβολή", "δήλωση", "καταβολή"
]


def extract_external_id(url: str) -> str:
    """Create stable external ID from URL."""
    return f"mtos_{hashlib.sha256(url.encode()).hexdigest()[:16]}"


async def fetch_mitos_updates() -> dict:
    """
    Fetch recent updates from MITOS.
    In production, this would use MITOS's API if available.
    For now, we implement a basic HTML scraper fallback.
    """
    logger.info("🔍 Fetching MITOS updates...")

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            # Try MITOS REST API first (if they have one)
            response = await client.get(
                MITOS_SEARCH_URL,
                headers={"User-Agent": USER_AGENT},
                params={"per_page": 20, "_embed": True}
            )
            
            if response.status_code != 200:
                raise Exception(f"MITOS API returned {response.status_code}")
            
            posts = response.json()
            
        except Exception as e:
            # Fallback: Try scraping the main page
            logger.warning(f"MITOS API not available ({e}), trying HTML scraping")
            
            response = await client.get(
                MITOS_BASE_URL,
                headers={"User-Agent": USER_AGENT},
            )
            
            if response.status_code != 200:
                return {"status": "error", "error": f"MITOS unavailable: {response.status_code}", "new": 0}
            
            # Parse HTML to find recent articles
            soup = BeautifulSoup(response.text, "html.parser")
            posts = []
            
            # Look for article links - this is a simplified example
            for link in soup.find_all("a", href=True)[:20]:
                href = link.get("href")
                if "/index.php/" in href or "/?" in href:
                    posts.append({
                        "link": href,
                        "title": link.get_text(strip=True) or "MITOS Update",
                    })

    total_entries = len(posts)
    logger.info(f"📡 Received {total_entries} entries from MITOS")

    new_count = 0
    skipped_count = 0
    errors = []

    async with AsyncSessionLocal() as session:
        for post in posts:
            try:
                link = post.get("link") or post.get("url")
                if not link:
                    skipped_count += 1
                    continue

                external_id = extract_external_id(link)

                # Check for existing article
                existing = await session.execute(
                    select(Article.id).where(Article.external_id == external_id)
                )
                if existing.scalar_one_or_none() is not None:
                    skipped_count += 1
                    continue

                title = post.get("title", "MITOS Update")
                
                # Check if accounting-relevant
                content = post.get("content", {}).get("rendered", "") if isinstance(post.get("content"), dict) else ""
                content_lower = (title + " " + content).lower()
                
                is_relevant = any(kw in content_lower for kw in ACCOUNTING_KEYWORDS)
                if not is_relevant:
                    logger.debug(f"Skipping non-accounting relevant: {title[:50]}")
                    skipped_count += 1
                    continue

                # Extract date if available
                published_at = None
                if post.get("date"):
                    try:
                        published_at = datetime.fromisoformat(post["date"].replace("Z", "+00:00"))
                    except:
                        pass

                body = content if content else post.get("excerpt", {}).get("rendered", "") if isinstance(post.get("excerpt"), dict) else ""
                if isinstance(body, dict):
                    body = body.get("rendered", "")

                # Create article
                article = Article(
                    id=f"cuid_{external_id}",
                    external_id=external_id,
                    title=title[:500],  # Truncate if too long
                    summary=BeautifulSoup(body, "html.parser").get_text()[:500] if body else None,
                    body=body[:10000] if body else None,
                    source_url=link,
                    source=ArticleSource.MITOS,
                    priority=ArticlePriority.INFORMATIONAL,
                    status=ArticleStatus.PENDING,
                    published_at=published_at,
                    scraped_at=datetime.now(timezone.utc),
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )

                session.add(article)
                new_count += 1
                logger.info(f"✅ New MITOS article: {title[:60]}...")

            except Exception as e:
                error_msg = f"Error processing entry: {e}"
                logger.error(error_msg)
                errors.append(error_msg)
                continue

        if new_count > 0:
            await session.commit()
            logger.info(f"💾 Committed {new_count} new MITOS articles")

    result = {
        "status": "success",
        "new": new_count,
        "skipped": skipped_count,
        "total_in_feed": total_entries,
        "errors": errors,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    logger.info(f"📊 MITOS Radar: {new_count} new, {skipped_count} skipped")
    return result


async def fetch_latest(limit: int = 10) -> list[dict]:
    """Fetch recent MITOS entries without persisting them."""
    items: list[dict] = []

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            response = await client.get(
                MITOS_SEARCH_URL,
                headers={"User-Agent": USER_AGENT},
                params={"per_page": max(limit, 10), "_embed": True}
            )
            response.raise_for_status()
            posts = response.json()
        except Exception as exc:
            logger.warning(f"MITOS preview API unavailable ({exc}), trying HTML scraping")
            response = await client.get(
                MITOS_BASE_URL,
                headers={"User-Agent": USER_AGENT},
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            posts = []
            for link in soup.find_all("a", href=True)[:20]:
                href = link.get("href")
                if "/index.php/" in href or "/?" in href:
                    posts.append({
                        "link": href,
                        "title": link.get_text(strip=True) or "MITOS Update",
                    })

    for post in posts:
        if len(items) >= limit:
            break

        link = post.get("link") or post.get("url")
        if not link:
            continue

        title = post.get("title", "MITOS Update")
        content = post.get("content", {}).get("rendered", "") if isinstance(post.get("content"), dict) else ""
        content_lower = (title + " " + content).lower()
        is_relevant = any(kw in content_lower for kw in ACCOUNTING_KEYWORDS)
        if not is_relevant:
            continue

        published_at = None
        if post.get("date"):
            try:
                published_at = datetime.fromisoformat(post["date"].replace("Z", "+00:00"))
            except Exception:
                published_at = None

        body = content if content else post.get("excerpt", {}).get("rendered", "") if isinstance(post.get("excerpt"), dict) else ""
        if isinstance(body, dict):
            body = body.get("rendered", "")

        items.append({
            "external_id": extract_external_id(link),
            "title": title[:500],
            "summary": BeautifulSoup(body, "html.parser").get_text()[:500] if body else None,
            "body": body[:10000] if body else None,
            "source_url": link,
            "source": "MITOS",
            "published_at": published_at.isoformat() if published_at else None,
            "priority": "INFORMATIONAL",
            "status": "PENDING",
            "source_type": "update",
        })

    return items


async def run_radar_loop():
    """Continuous loop for MITOS radar."""
    logger.info(f"🛰️  MITOS Radar started (interval: {FETCH_INTERVAL_SECONDS}s)")

    while True:
        try:
            result = await fetch_mitos_updates()
            logger.info(f"MITOS cycle result: {result}")
        except Exception as e:
            logger.error(f"MITOS radar cycle failed: {e}")

        await asyncio.sleep(FETCH_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    asyncio.run(run_radar_loop())
