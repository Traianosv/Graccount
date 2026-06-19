"""
Scraper Coordinator — Unified multi-source scraper with AI processing
======================================================================
Orchestrates Taxheaven + Diavgeia + Mitos scrapers every 30 min.
Deduplicates by external_id, saves PENDING articles, then runs AI
summarization pipeline to promote them to PROCESSED (visible on dashboard).

On first boot, processes all existing PENDING articles.
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, or_

from app.db import AsyncSessionLocal
from app.db.models import Article, ArticleSource, ArticlePriority, ArticleStatus

logger = logging.getLogger("graccount.scraper.coordinator")

SCRAPE_INTERVAL_SECONDS = int(os.getenv("SCRAPE_INTERVAL_SECONDS", "1800"))  # 30 min
AI_CONCURRENCY = int(os.getenv("AI_PROCESS_CONCURRENCY", "3"))  # parallel AI calls
WORKER_URL = os.getenv("WORKER_URL", "http://localhost:8001")

# ─── Dedup & Save ──────────────────────────────────────────

async def _save_new_articles(session, scraped: list[dict], source: ArticleSource) -> int:
    """Save non-duplicate articles. Returns count of new rows."""
    new_count = 0
    for item in scraped:
        ext_id = item.get("external_id")
        if not ext_id:
            continue

        existing = await session.execute(
            select(Article.id).where(Article.external_id == ext_id)
        )
        if existing.scalar_one_or_none() is not None:
            continue

        article = Article(
            id=f"cuid_{ext_id}",
            external_id=ext_id,
            title=item.get("title", "Untitled"),
            summary=item.get("summary"),
            body=item.get("body", ""),
            source_url=item.get("source_url"),
            source=source,
            priority=ArticlePriority.INFORMATIONAL,
            status=ArticleStatus.PENDING,
            published_at=item.get("published_at"),
            scraped_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(article)
        new_count += 1

    if new_count > 0:
        await session.commit()
    return new_count


# ─── Article Body Enrichment ──────────────────────────────

ENRICH_TIMEOUT = int(os.getenv("ENRICH_TIMEOUT", "15"))

_CONTENT_SELECTORS = [
    "article",
    "[role='main']",
    "main",
    ".post-content",
    ".entry-content",
    ".article-content",
    ".content",
    "#content",
    ".field--name-body",
]


def _extract_main_text(html: str) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")

    for tag in ["script", "style", "nav", "header", "footer", "aside"]:
        for el in soup.find_all(tag):
            el.decompose()

    for selector in _CONTENT_SELECTORS:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(separator=" ", strip=True)
            if len(text) > 300:
                return text

    paragraphs = soup.find_all("p")
    text = " ".join(p.get_text(strip=True) for p in paragraphs if len(p.get_text(strip=True)) > 40)
    if len(text) > 300:
        return text

    body = soup.find("body")
    if body:
        text = body.get_text(separator=" ", strip=True)
        if len(text) > 300:
            return text

    return ""


async def enrich_body_from_url(source_url: str, current_body: str = "") -> str:
    """Fetch full article text from source_url if current body is too short."""
    if len(current_body) > 500:
        return current_body
    if not source_url or "example" in source_url:
        return current_body

    import httpx
    try:
        async with httpx.AsyncClient(
            timeout=ENRICH_TIMEOUT,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; GraccountBot/1.0; +https://graccount.gr)",
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
            },
        ) as client:
            resp = await client.get(source_url)
            if resp.status_code != 200:
                logger.debug(f"enrich_body got {resp.status_code} for {source_url}")
                return current_body

            text = _extract_main_text(resp.text)
            if not text or len(text) <= len(current_body):
                return current_body

            logger.info(f"  enriched body: {len(text)} chars from {source_url}")
            return text[:10000]
    except Exception as e:
        logger.debug(f"enrich_body failed for {source_url}: {e}")
        return current_body


# ─── AI Processing Pipeline ───────────────────────────────

async def _call_ai_summarize(body: str) -> dict:
    """Call worker summarization endpoint."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{WORKER_URL}/summarize/",
                json={"article_id": "batch", "body": body[:8000]},
            )
            if resp.is_success:
                return resp.json()
    except Exception as e:
        logger.warning(f"AI summarize call failed: {e}")
    return {
        "subject": body[:100],
        "action_required": [],
        "affected_parties": ["All"],
        "priority": "INFORMATIONAL",
    }


async def _process_article(article: Article):
    """Run AI summarization on a single PENDING article, promote to PROCESSED + add to RAG."""
    body = article.body or article.summary or article.title

    # Enrich short body from source URL before AI processing
    enriched = await enrich_body_from_url(article.source_url or "", body)
    if enriched != body:
        body = enriched

    if len(body) < 20:
        async with AsyncSessionLocal() as session:
            stmt = select(Article).where(Article.id == article.id)
            result = await session.execute(stmt)
            a = result.scalar_one_or_none()
            if a:
                a.status = ArticleStatus.PROCESSED
                a.processed_at = datetime.now(timezone.utc)
                await session.commit()
        return

    summary_data = await _call_ai_summarize(body)

    async with AsyncSessionLocal() as session:
        stmt = select(Article).where(Article.id == article.id)
        result = await session.execute(stmt)
        a = result.scalar_one_or_none()
        if not a:
            return

        a.summary = summary_data.get("subject", a.summary)
        action_required = summary_data.get("action_required", [])
        a.action_required = "\n".join(action_required) if action_required else a.action_required
        affected = summary_data.get("affected_parties", [])
        a.affected_parties = ", ".join(affected) if affected else a.affected_parties

        priority_str = summary_data.get("priority", "INFORMATIONAL")
        if hasattr(ArticlePriority, priority_str):
            a.priority = ArticlePriority[priority_str]

        a.body = body
        a.status = ArticleStatus.PROCESSED
        a.processed_at = datetime.now(timezone.utc)
        await session.commit()

    # Add to RAG knowledge base so chat can search it
    from app.services.law_rag import add_article_rag
    add_article_rag(
        title=article.title,
        summary=a.summary if a else article.summary,
        body=body,
        source_url=article.source_url or "",
        source=article.source.value if hasattr(article.source, 'value') else str(article.source),
    )


async def process_all_pending(limit: int = 50):
    """Run AI processing on all PENDING articles (up to `limit` per cycle)."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Article)
            .where(Article.status == ArticleStatus.PENDING)
            .order_by(Article.scraped_at.asc())
            .limit(limit)
        )
        pending = result.scalars().all()

    if not pending:
        return 0

    logger.info(f"AI-processing {len(pending)} PENDING articles...")
    sem = asyncio.Semaphore(AI_CONCURRENCY)

    async def _process_with_sem(a):
        async with sem:
            try:
                await _process_article(a)
                logger.info(f"  PROCESSED: {a.id} ({a.title[:50]})")
            except Exception as e:
                logger.error(f"  FAILED {a.id}: {e}")

    await asyncio.gather(*[_process_with_sem(a) for a in pending])
    return len(pending)


# ─── Run all scrapers ─────────────────────────────────────

async def run_all_scrapers() -> dict:
    """Run every available scraper and save new articles."""
    # Import scrapers
    from app.services.taxheaven_radar import fetch_and_ingest as scrape_taxheaven
    from app.services.diavgeia_scraper import scrape as scrape_diavgeia
    from app.services.mitos_scraper import scrape as scrape_mitos

    results = {}

    # 1. Taxheaven RSS
    try:
        tax_result = await scrape_taxheaven()
        results["taxheaven"] = {"new": tax_result.get("new", 0), "skipped": tax_result.get("skipped", 0)}
    except Exception as e:
        logger.error(f"Taxheaven scrape failed: {e}")
        results["taxheaven"] = {"error": str(e)}

    # 2. Diavgeia via HTTP
    try:
        diavgeia_items = await scrape_diavgeia()
        async with AsyncSessionLocal() as session:
            new = await _save_new_articles(session, diavgeia_items, ArticleSource.DIAVGEIA)
        results["diavgeia"] = {"found": len(diavgeia_items), "new": new}
    except Exception as e:
        logger.error(f"Diavgeia scrape failed: {e}")
        results["diavgeia"] = {"error": str(e)}

    # 3. Mitos via HTTP
    try:
        mitos_items = await scrape_mitos()
        async with AsyncSessionLocal() as session:
            new = await _save_new_articles(session, mitos_items, ArticleSource.MITOS)
        results["mitos"] = {"found": len(mitos_items), "new": new}
    except Exception as e:
        logger.error(f"Mitos scrape failed: {e}")
        results["mitos"] = {"error": str(e)}

    return results


# ─── Main loop ────────────────────────────────────────────

async def run_coordinator_loop(initial_batch_size: int = 120):
    """
    Continuous loop:
    1. Process all existing PENDING articles (first run)
    2. Scrape all sources every 30 min
    3. AI-process newly scraped articles
    """
    logger.info(f"Scraper Coordinator started (interval: {SCRAPE_INTERVAL_SECONDS}s)")

    # Phase 1: Process existing pending articles
    processed = await process_all_pending(limit=initial_batch_size)
    if processed > 0:
        logger.info(f"Initial batch: AI-processed {processed} articles")
    else:
        logger.info("No pending articles to process initially")

    # Phase 2: Continuous loop
    while True:
        try:
            logger.info("Running all scrapers...")
            scrape_results = await run_all_scrapers()
            logger.info(f"Scrape results: {json.dumps(scrape_results, ensure_ascii=False)}")

            # AI-process any new PENDING articles from this cycle
            newly_processed = await process_all_pending(limit=50)
            if newly_processed:
                logger.info(f"Cycle complete: AI-processed {newly_processed} new articles")
        except Exception as e:
            logger.error(f"Coordinator cycle failed: {e}")

        await asyncio.sleep(SCRAPE_INTERVAL_SECONDS)


async def run_one_cycle() -> dict:
    """Run a single scrape+AI cycle (used for manual trigger / API)."""
    scrape_results = await run_all_scrapers()
    processed = await process_all_pending(limit=50)
    return {
        "scrape": scrape_results,
        "ai_processed": processed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
