"""Embeddings router — Pinecone vector storage and search (PRD §4.3)."""

import os
import logging
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from openai import AsyncOpenAI
from pinecone import Pinecone, ServerlessSpec

logger = logging.getLogger("graccount.embeddings")

router = APIRouter()

# Initialize clients
openai_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY", "sk-test-dummy"))

# Initialize Pinecone
pinecone_api_key = os.getenv("PINECONE_API_KEY", "")
pc = Pinecone(api_key=pinecone_api_key) if pinecone_api_key else None

INDEX_NAME = "graccount-articles"


async def get_embedding(text: str) -> list[float]:
    """Get text embedding using OpenAI text-embedding-3-small."""
    try:
        response = await openai_client.embeddings.create(
            model="text-embedding-3-small",
            input=text[:8000]  # Max 8k chars for embedding
        )
        return response.data[0].embedding
    except Exception as e:
        logger.error(f"Embedding generation failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to generate embedding")


def ensure_index_exists():
    """Ensure the Pinecone index exists."""
    if not pc:
        raise HTTPException(status_code=503, detail="Pinecone not configured")
    
    if INDEX_NAME not in [idx.name for idx in pc.list_indexes()]:
        pc.create_index(
            name=INDEX_NAME,
            dimension=1536,  # text-embedding-3-small dimensions
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region="us-east-1")
        )
    
    return pc.Index(INDEX_NAME)


class EmbedRequest(BaseModel):
    article_id: str
    text: str = Field(..., description="Text to embed")


class EmbedResponse(BaseModel):
    article_id: str
    pinecone_id: str
    embedding_model: str
    status: str


class SearchRequest(BaseModel):
    query: str = Field(..., description="Natural language query")
    source: Optional[str] = Field(default=None, description="Filter by source")
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    categories: Optional[list[str]] = None
    top_k: int = Field(default=20, ge=1, le=100)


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


@router.post("/create-embedding", response_model=EmbedResponse)
async def create_embedding(request: EmbedRequest):
    """
    Create and store vector embedding for an article.
    Used for semantic search capability.
    """
    logger.info(f"📊 Creating embedding for article {request.article_id}")
    
    try:
        if not pc:
            raise HTTPException(status_code=503, detail="Pinecone not configured")
        
        index = ensure_index_exists()
        
        # Generate embedding
        embedding = await get_embedding(request.text)
        
        # Store in Pinecone
        pinecone_id = f"article_{request.article_id}"
        
        index.upsert(
            vectors=[{
                "id": pinecone_id,
                "values": embedding,
                "metadata": {
                    "article_id": request.article_id,
                    "created_at": datetime.utcnow().isoformat()
                }
            }],
            namespace="default"
        )
        
        return EmbedResponse(
            article_id=request.article_id,
            pinecone_id=pinecone_id,
            embedding_model="text-embedding-3-small",
            status="stored"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Embedding storage failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search", response_model=SearchResponse)
async def semantic_search(request: SearchRequest):
    """
    Vector-based semantic search across all legal documents.
    
    Example query: "What are the new rules for social tourism?"
    """
    logger.info(f"🔍 Searching for: {request.query}")
    
    try:
        if not pc:
            # Fallback to empty results
            return SearchResponse(results=[], total=0, query=request.query)
        
        index = ensure_index_exists()
        
        # Generate query embedding
        query_embedding = await get_embedding(request.query)
        
        # Build metadata filter
        filter_dict = {}
        if request.source:
            filter_dict["source"] = request.source
        if request.categories and len(request.categories) > 0:
            filter_dict["category"] = {"$in": request.categories}
        
        # Search Pinecone
        search_results = index.query(
            vector=query_embedding,
            top_k=request.top_k,
            filter=filter_dict if filter_dict else None,
            include_metadata=True
        )
        
        # Format results - in production, hydrate from PostgreSQL
        results = []
        for match in search_results.matches:
            metadata = match.metadata or {}
            results.append(SearchResult(
                article_id=metadata.get("article_id", "unknown"),
                title=metadata.get("title", "Untitled"),
                summary=metadata.get("summary"),
                source=metadata.get("source", "UNKNOWN"),
                published_at=metadata.get("published_at"),
                score=match.score,
                source_url=metadata.get("source_url")
            ))
        
        return SearchResponse(
            results=results,
            total=len(results),
            query=request.query
        )
        
    except Exception as e:
        logger.error(f"Search failed: {e}")
        # Return empty results on error rather than failing
        return SearchResponse(results=[], total=0, query=request.query)


@router.get("/status")
async def embeddings_status():
    """Check if embeddings/Pinecone is configured."""
    return {
        "configured": bool(pc),
        "index_name": INDEX_NAME if pc else None,
        "model": "text-embedding-3-small"
    }