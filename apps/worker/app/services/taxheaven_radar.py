"""
Taxheaven Radar — RSS Feed Scraper
====================================
Monitors Taxheaven RSS feeds for new articles.
Runs every 15 minutes, deduplicates by link, cleans HTML from Greek text,
saves raw data to PostgreSQL with status PENDING (awaiting AI analysis).

Feeds (discovered from page source):
  - News:      https://www.taxheaven.gr/bibliothiki/soft/xml/soft_new.xml
  - Decisions: https://www.taxheaven.gr/bibliothiki/soft/xml/soft_law.xml
  - Laws:      https://www.taxheaven.gr/bibliothiki/soft/xml/soft_lawl.xml
  - Deadlines: https://www.taxheaven.gr/bibliothiki/soft/xml/soft_dat.xml
  - Articles:  https://www.taxheaven.gr/bibliothiki/soft/xml/soft_art.xml
"""

import asyncio
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Optional

import feedparser
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.db.models import Article, ArticleSource, ArticleStatus, ArticlePriority

logger = logging.getLogger("graccount.radar.taxheaven")

# Correct RSS feed URLs from Taxheaven
TAXHEAVEN_FEEDS = [
    {"url": "https://www.taxheaven.gr/bibliothiki/soft/xml/soft_new.xml", "source_type": "news"},
    {"url": "https://www.taxheaven.gr/bibliothiki/soft/xml/soft_law.xml", "source_type": "decision"},
    {"url": "https://www.taxheaven.gr/bibliothiki/soft/xml/soft_lawl.xml", "source_type": "law"},
    {"url": "https://www.taxheaven.gr/bibliothiki/soft/xml/soft_dat.xml", "source_type": "deadline"},
    {"url": "https://www.taxheaven.gr/bibliothiki/soft/xml/soft_art.xml", "source_type": "article"},
]

FETCH_INTERVAL_SECONDS = 15 * 60  # 15 minutes
USER_AGENT = "Graccount-Radar/1.0 (+https://graccount.gr)"
WORKER_URL = os.getenv("WORKER_URL", "http://localhost:8001")

# Accounting-relevant keywords for filtering
ACCOUNTING_KEYWORDS = [
    "ΦΠΑ", "φόρο", "φορολογ", "ΕΝΦΙΑ", "παράταση", "προθεσμία",
    "εγκύκλιο", "απόφαση", "νόμο", "ασφαλιστ", "εργασία",
    "μισθό", "εισφορ", "δήλωση", "υποβολή", "πληρωμή",
    "tax", "VAT", "deadline", "extension",
]


def clean_html(raw_html: Optional[str]) -> Optional[str]:
    if not raw_html:
        return None
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip() or None


def parse_published_date(entry: dict) -> Optional[datetime]:
    if hasattr(entry, "published_parsed") and entry.published_parsed:
        from time import mktime
        return datetime.fromtimestamp(mktime(entry.published_parsed), tz=timezone.utc)
    if hasattr(entry, "published") and entry.published:
        try:
            return datetime.fromisoformat(entry.published.replace("Z", "+00:00"))
        except ValueError:
            pass
    return None


def generate_external_id(link: str) -> str:
    return f"txh_{hashlib.sha256(link.encode()).hexdigest()[:16]}"


def is_accounting_relevant(title: str, summary: str = "") -> bool:
    content = (title + " " + summary).lower()
    return any(kw.lower() in content for kw in ACCOUNTING_KEYWORDS)


async def process_article_ai(article_id: str, body: str):
    """Call the worker AI pipeline to summarize, extract dates, and embed."""
    try:
        # Summarize
        async with __import__("httpx", fromlist=["AsyncClient"]).AsyncClient(timeout=60.0) as client:
            sum_resp = await client.post(
                f"{WORKER_URL}/summarize",
                json={"article_id": article_id, "body": body[:8000]},
            )
            if sum_resp.is_success:
                summary = sum_resp.json()
                
                # Update article with AI summary
                async with AsyncSessionLocal() as session:
                    stmt = select(Article).where(Article.id == article_id)
                    result = await session.execute(stmt)
                    article = result.scalar_one_or_none()
                    if article:
                        article.summary = summary.get("subject", article.summary)
                        article.action_required = "\n".join(summary.get("action_required", [])) or article.action_required
                        article.affected_parties = ", ".join(summary.get("affected_parties", [])) or article.affected_parties
                        priority_str = summary.get("priority", "INFORMATIONAL")
                        if hasattr(ArticlePriority, priority_str):
                            article.priority = ArticlePriority[priority_str]
                        article.status = ArticleStatus.PROCESSED
                        article.processed_at = datetime.now(timezone.utc)
                        await session.commit()
                        logger.info(f"✅ AI summary applied to {article_id}")

            # Extract dates
            dates_resp = await client.post(
                f"{WORKER_URL}/extract-dates/",
                json={"article_id": article_id, "body": body[:8000]},
            )
            if dates_resp.is_success:
                dates_data = dates_resp.json()
                extracted_dates = dates_data.get("dates", [])
                if extracted_dates:
                    from app.db.models import DeadlineEventKind
                    async with AsyncSessionLocal() as session:
                        from sqlalchemy import text
                        for d in extracted_dates:
                            await session.execute(
                                text("""
                                    INSERT INTO extracted_dates (id, "articleId", date, kind, label, "createdAt")
                                    VALUES (:id, :article_id, :date, :kind, :label, :now)
                                    ON CONFLICT DO NOTHING
                                """),
                                {
                                    "id": f"ed_{article_id}_{d['date'][:10]}",
                                    "article_id": article_id,
                                    "date": d["date"],
                                    "kind": d.get("kind", "IMPLEMENTATION"),
                                    "label": d.get("label", ""),
                                    "now": datetime.now(timezone.utc),
                                }
                            )
                        await session.commit()
                        logger.info(f"📅 Dates extracted for {article_id}: {len(extracted_dates)} found")
    except Exception as e:
        logger.error(f"AI processing failed for {article_id}: {e}")


async def fetch_and_ingest() -> dict:
    """
    Fetch all Taxheaven RSS feeds, deduplicate, and save new articles.
    Returns summary dict.
    """
    logger.info("🔍 Fetching Taxheaven RSS feeds...")

    new_count = 0
    skipped_count = 0
    total_entries = 0
    errors = []

    async with AsyncSessionLocal() as session:
        for feed_config in TAXHEAVEN_FEEDS:
            feed_url = feed_config["url"]
            source_type = feed_config["source_type"]
            
            logger.info(f"📡 Fetching feed: {feed_url}")
            
            try:
                feed = feedparser.parse(feed_url, agent=USER_AGENT)
                
                if feed.bozo and not feed.entries:
                    error_msg = str(getattr(feed, "bozo_exception", "Unknown error"))
                    logger.warning(f"⚠️  Feed error for {feed_url}: {error_msg}")
                    continue

                total_entries += len(feed.entries)
                
                for entry in feed.entries:
                    try:
                        link = getattr(entry, "link", None)
                        if not link:
                            skipped_count += 1
                            continue

                        external_id = generate_external_id(link)

                        # Deduplication check
                        existing = await session.execute(
                            select(Article.id).where(Article.external_id == external_id)
                        )
                        if existing.scalar_one_or_none() is not None:
                            skipped_count += 1
                            continue

                        raw_title = getattr(entry, "title", "Untitled")
                        raw_summary = getattr(entry, "summary", None)
                        raw_content = None
                        if hasattr(entry, "content") and entry.content:
                            raw_content = entry.content[0].get("value", None)
                        if not raw_content:
                            raw_content = getattr(entry, "description", None)

                        # Also get category from feed
                        category_links = []
                        if hasattr(entry, "tags") and entry.tags:
                            category_links = [t.get("term", "") for t in entry.tags if hasattr(t, "term")]

                        published_at = parse_published_date(entry)

                        clean_title = clean_html(raw_title) or "Untitled"
                        clean_summary = clean_html(raw_summary)
                        clean_body = clean_html(raw_content)

                        # Skip non-accounting articles (but keep news feed items)
                        if source_type not in ["news", "deadline"]:
                            if not is_accounting_relevant(clean_title, clean_summary or ""):
                                skipped_count += 1
                                continue

                        body_text = clean_body or clean_summary or ""

                        article = Article(
                            id=f"cuid_{external_id}",
                            external_id=external_id,
                            title=clean_title,
                            summary=clean_summary,
                            body=body_text,
                            source_url=link,
                            source=ArticleSource.TAXHEAVEN,
                            priority=ArticlePriority.INFORMATIONAL,
                            status=ArticleStatus.PENDING,
                            published_at=published_at,
                            scraped_at=datetime.now(timezone.utc),
                            created_at=datetime.now(timezone.utc),
                            updated_at=datetime.now(timezone.utc),
                        )

                        session.add(article)
                        new_count += 1
                        logger.info(f"✅ New article: \"{clean_title[:60]}...\"")

                    except Exception as e:
                        error_msg = f"Error processing entry: {e}"
                        logger.error(error_msg)
                        errors.append(error_msg)
                        continue

            except Exception as e:
                logger.error(f"Failed to fetch feed {feed_url}: {e}")
                errors.append(f"Feed {feed_url}: {e}")
                continue

        if new_count > 0:
            await session.commit()
            logger.info(f"💾 Committed {new_count} new articles to database")

    result = {
        "status": "success",
        "new": new_count,
        "skipped": skipped_count,
        "total_in_feed": total_entries,
        "errors": errors,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    logger.info(f"📊 Radar complete: {new_count} new, {skipped_count} skipped")
    return result


async def fetch_latest(limit_per_feed: int = 5) -> list[dict]:
    """Fetch recent Taxheaven entries without persisting them."""
    items: list[dict] = []

    for feed_config in TAXHEAVEN_FEEDS:
        feed_url = feed_config["url"]
        source_type = feed_config["source_type"]

        try:
            feed = await asyncio.to_thread(feedparser.parse, feed_url, agent=USER_AGENT)
        except Exception as exc:
            logger.warning(f"Preview fetch failed for {feed_url}: {exc}")
            continue

        collected = 0
        for entry in feed.entries:
            if collected >= limit_per_feed:
                break

            link = getattr(entry, "link", None)
            if not link:
                continue

            raw_title = getattr(entry, "title", "Untitled")
            raw_summary = getattr(entry, "summary", None)
            raw_content = None
            if hasattr(entry, "content") and entry.content:
                raw_content = entry.content[0].get("value", None)
            if not raw_content:
                raw_content = getattr(entry, "description", None)

            clean_title = clean_html(raw_title) or "Untitled"
            clean_summary = clean_html(raw_summary)
            clean_body = clean_html(raw_content)

            if source_type not in ["news", "deadline"] and not is_accounting_relevant(clean_title, clean_summary or ""):
                continue

            items.append({
                "external_id": generate_external_id(link),
                "title": clean_title,
                "summary": clean_summary,
                "body": clean_body or clean_summary or "",
                "source_url": link,
                "source": "TAXHEAVEN",
                "published_at": parse_published_date(entry).isoformat() if parse_published_date(entry) else None,
                "priority": "INFORMATIONAL",
                "status": "PENDING",
                "source_type": source_type,
            })
            collected += 1

    return items


async def run_radar_loop():
    """Continuous loop that fetches new articles every 15 minutes (saves as PENDING, no auto-AI)."""
    logger.info(f"🛰️  Taxheaven Radar started (interval: {FETCH_INTERVAL_SECONDS}s)")

    while True:
        try:
            result = await fetch_and_ingest()
            logger.info(f"Cycle result: {result}")
        except Exception as e:
            logger.error(f"Radar cycle failed: {e}")

        await asyncio.sleep(FETCH_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    asyncio.run(run_radar_loop())
