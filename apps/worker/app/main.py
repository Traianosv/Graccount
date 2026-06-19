"""
Graccount AI Worker — FastAPI
Handles: Smart Search, Embeddings, GPT Summarization, Date Extraction, Radar Scrapers
"""

import asyncio
import logging
import os
from typing import Optional
from dotenv import load_dotenv

# Must load .env BEFORE any router/service modules read env vars.
# Override inherited shell vars so the project-local worker config wins.
load_dotenv(override=True)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.routers import search, summarize, extract_dates, embeddings, radar, qa, chat
from app.services.scraper_coordinator import run_coordinator_loop, run_one_cycle
from app.services.law_rag import add_article_rag, get_rag_status
from fastapi import Query
from pydantic import BaseModel

logger = logging.getLogger("graccount.worker")

_scraper_task: Optional[asyncio.Task] = None
_rag_task: Optional[asyncio.Task] = None


@asynccontextmanager
async def lifespan(application: FastAPI):
    global _scraper_task
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    if os.environ.get("ENABLE_RADAR_LOOP", "false").lower() == "true":
        from app.services.taxheaven_radar import run_radar_loop
        _scraper_task = asyncio.create_task(run_radar_loop())
        logger.info("🛰️  Taxheaven Radar background loop started")
    if os.environ.get("ENABLE_SCRAPER_COORDINATOR", "true").lower() == "true":
        _scraper_task = asyncio.create_task(run_coordinator_loop(initial_batch_size=120))
        logger.info("🤖 Scraper Coordinator background loop started")
        _rag_task = asyncio.create_task(_bulk_load_articles_to_rag())
    logger.info("🚀 Graccount AI Worker starting...")
    yield
    if _scraper_task and not _scraper_task.done():
        _scraper_task.cancel()
        logger.info("🛑 Scraper Coordinator background loop stopped")
    if _rag_task and not _rag_task.done():
        _rag_task.cancel()
    logger.info("👋 Graccount AI Worker shutting down...")


app = FastAPI(
    title="Graccount AI Worker",
    description="AI processing layer for Graccount — The Interpreter (PRD §4.2)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(qa.router, prefix="/qa", tags=["Q&A"])
app.include_router(search.router, prefix="/search", tags=["Smart Search"])
app.include_router(chat.router, prefix="/chat", tags=["Chat"])
app.include_router(summarize.router, prefix="/summarize", tags=["Summarization"])
app.include_router(extract_dates.router, prefix="/extract-dates", tags=["Date Extraction"])
app.include_router(embeddings.router, prefix="/embeddings", tags=["Embeddings"])
app.include_router(radar.router, prefix="/radar", tags=["Radar Scrapers"])


async def _bulk_load_articles_to_rag():
    """Load all existing PROCESSED articles into the RAG index on startup."""
    logger.info("Bulk-loading existing articles into RAG...")
    try:
        from app.db import AsyncSessionLocal
        from app.db.models import Article, ArticleStatus
        from sqlalchemy import select

        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Article).where(Article.status == ArticleStatus.PROCESSED)
            )
            articles = result.scalars().all()

        count = 0
        for a in articles:
            add_article_rag(
                title=a.title,
                summary=a.summary or "",
                body=a.body or "",
                source_url=a.source_url or "",
                source=a.source.value if hasattr(a.source, 'value') else str(a.source),
            )
            count += 1

        status = get_rag_status()
        logger.info(f"Bulk-loaded {count} articles into RAG (total: {status.get('articles_in_rag', 0)})")
    except Exception as e:
        logger.warning(f"Bulk RAG article load failed (non-fatal): {e}")


class RagArticleRequest(BaseModel):
    title: str
    summary: str = ""
    body: str = ""
    source_url: str = ""
    source: str = "TAXHEAVEN"


@app.post("/rag/add-article")
async def rag_add_article(req: RagArticleRequest):
    """Add a single article to the RAG knowledge base."""
    try:
        add_article_rag(
            title=req.title,
            summary=req.summary,
            body=req.body,
            source_url=req.source_url,
            source=req.source,
        )
        return {"success": True, "articles_in_rag": get_rag_status().get("articles_in_rag", 0)}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "graccount-ai-worker",
        "scraper_loop": _scraper_task is not None and not _scraper_task.done() if _scraper_task else False,
        "rag_bulk_loading": _rag_task is not None and not _rag_task.done() if _rag_task else False,
        "rag": get_rag_status(),
    }


@app.post("/coordinator/run")
async def trigger_coordinator():
    """Manually trigger one scrape + AI processing cycle."""
    result = await run_one_cycle()
    return {"success": True, "data": result}


@app.post("/rag/backfill-enrich")
async def backfill_enrich_articles():
    """Re-process all PROCESSED articles with short bodies: enrich from URL, update DB + RAG."""
    logger.info("Backfill: enriching existing article bodies from source URLs...")
    try:
        from app.db import AsyncSessionLocal
        from app.db.models import Article, ArticleStatus
        from sqlalchemy import select
        from app.services.scraper_coordinator import enrich_body_from_url
        from app.services.law_rag import add_article_rag

        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Article).where(
                    Article.status == ArticleStatus.PROCESSED,
                    Article.source_url.isnot(None),
                    Article.source_url != "",
                ).order_by(Article.scraped_at.desc())
            )
            articles = result.scalars().all()

        enriched = 0
        skipped = 0
        for art in articles:
            body = art.body or art.summary or art.title
            if len(body) > 500:
                skipped += 1
                continue
            new_body = await enrich_body_from_url(art.source_url or "", body)
            if new_body != body and len(new_body) > 100:
                async with AsyncSessionLocal() as session:
                    stmt = select(Article).where(Article.id == art.id)
                    result = await session.execute(stmt)
                    a = result.scalar_one_or_none()
                    if a:
                        a.body = new_body
                        await session.commit()
                add_article_rag(
                    title=art.title,
                    summary=art.summary or "",
                    body=new_body,
                    source_url=art.source_url or "",
                    source=art.source.value if hasattr(art.source, 'value') else str(art.source),
                )
                enriched += 1
                logger.info(f"  backfilled: {art.title[:50]} ({len(new_body)} chars)")
            else:
                skipped += 1

        return {
            "success": True,
            "enriched": enriched,
            "skipped": skipped,
            "total": len(articles),
        }
    except Exception as e:
        logger.error(f"Backfill failed: {e}")
        return {"success": False, "error": str(e)}
