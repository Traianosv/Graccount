"""Smart Search router — vector-based search across legal documents (PRD §4.3)."""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import AsyncSessionLocal
from app.db.models import Article

logger = logging.getLogger("graccount.search")

router = APIRouter()


class SearchRequest(BaseModel):
    query: str
    source: Optional[str] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    categories: Optional[list[str]] = None
    top_k: int = 20


class SearchResult(BaseModel):
    article_id: str
    title: str
    summary: Optional[str]
    source: str
    published_at: Optional[datetime]
    score: float
    source_url: Optional[str]


class SearchResponse(BaseModel):
    results: list[SearchResult]
    total: int
    query: str


@router.post("/", response_model=SearchResponse)
async def smart_search(request: SearchRequest):
    """
    Vector-based semantic search using Pinecone.
    Falls back to PostgreSQL full-text search if Pinecone unavailable.
    
    Example: "What are the new rules for social tourism?"
    """
    logger.info(f"🔍 Smart search: {request.query}")
    
    # Try vector search first
    try:
        # Import embeddings router functionality
        from app.routers.embeddings import semantic_search as vector_search
        
        vector_response = await vector_search(request)
        if vector_response.results:
            return vector_response
    except Exception as e:
        logger.warning(f"Vector search failed, falling back to PostgreSQL: {e}")
    
    # Fallback: PostgreSQL full-text search
    async with AsyncSessionLocal() as session:
        # Build filter conditions
        conditions = []
        
        if request.source:
            conditions.append(Article.source == request.source)
        
        if request.date_from:
            conditions.append(Article.published_at >= request.date_from)
        
        if request.date_to:
            conditions.append(Article.published_at <= request.date_to)
        
        # Text search on title, summary, body
        search_term = f"%{request.query}%"
        conditions.append(
            (Article.title.ilike(search_term)) |
            (Article.summary.ilike(search_term)) |
            (Article.body.ilike(search_term))
        )
        
        # Query articles
        stmt = (
            select(Article)
            .where(*conditions)
            .order_by(Article.published_at.desc())
            .limit(request.top_k)
        )
        
        result = await session.execute(stmt)
        articles = result.scalars().all()
        
        # Convert to search results with simulated scores
        results = []
        for idx, article in enumerate(articles):
            # Simulate a score (1.0 for exact match, lower for partial)
            score = 1.0 - (idx * 0.1)
            
            results.append(SearchResult(
                article_id=article.id,
                title=article.title,
                summary=article.summary,
                source=article.source.value if hasattr(article.source, 'value') else str(article.source),
                published_at=article.published_at,
                score=max(score, 0.5),
                source_url=article.source_url
            ))
        
        return SearchResponse(
            results=results,
            total=len(results),
            query=request.query
        )


@router.get("/suggestions")
async def search_suggestions(q: str = Query(..., min_length=2)):
    """Get search suggestions based on query prefix."""
    async with AsyncSessionLocal() as session:
        stmt = (
            select(Article.title)
            .where(Article.title.ilike(f"%{q}%"))
            .distinct()
            .limit(10)
        )
        
        result = await session.execute(stmt)
        titles = result.scalars().all()
        
        return {"suggestions": list(titles)}