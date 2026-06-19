"""Q&A Router — Ask questions about specific articles (PRD §4.3 Smart Search)."""

import os
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from openai import AsyncOpenAI
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.db.models import Article

logger = logging.getLogger("graccount.qa")

router = APIRouter()

openrouter_client = AsyncOpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    default_headers={
        "HTTP-Referer": "https://graccount.gr",
        "X-Title": "Graccount - Digital Compliance Assistant",
    },
)

QA_MODEL = os.getenv("QA_MODEL", "openrouter/owl-alpha")

# ─── Article body enrichment (fallback for short bodies) ──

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


async def _enrich_article_body(source_url: str, current_body: str) -> str:
    """Fetch full article text if current body is too short (<500 chars)."""
    if len(current_body) > 500 or not source_url or "example" in source_url:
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
                return current_body
            text = _extract_main_text(resp.text)
            if not text or len(text) <= len(current_body):
                return current_body
            logger.info(f"  qa enriched body: {len(text)} chars from {source_url}")
            return text[:10000]
    except Exception:
        return current_body


class AskRequest(BaseModel):
    article_id: str = Field(..., description="The article ID to ask about")
    question: str = Field(..., description="The user's question about this article")
    article_context: Optional[dict] = Field(default=None, description="Optional article payload for fallback/live scraper items")


class AskResponse(BaseModel):
    article_id: str
    question: str
    answer: str
    disclaimer: str = "AI-generated answer based on this article. Verify at the original source."


SYSTEM_PROMPT_TEMPLATE = """You are a Greek legal and tax expert AI assistant for accountants.
You are given a specific legal/tax article and a question about it.

Your task: Answer the user's question based ONLY on the provided article content.
If the answer cannot be found in the article, say so clearly.

Rules:
- Answer in Greek
- Be specific and cite parts of the article when possible
- If the question is outside the article's scope, state that
- Keep answers concise but complete
- Include relevant deadlines, amounts, or specific numbers when mentioned
- If the article mentions action items, reference them in your answer"""


@router.post("/ask", response_model=AskResponse)
async def ask_question(request: AskRequest):
    """
    Ask a question about a specific article.
    The AI will answer based only on the article's content.
    """
    if not request.question or len(request.question.strip()) < 2:
        raise HTTPException(status_code=400, detail="Question too short")

    logger.info(f"💬 Q&A: article={request.article_id[:20]} question={request.question[:50]}")

    article = None
    try:
        async with AsyncSessionLocal() as session:
            stmt = select(Article).where(Article.id == request.article_id)
            result = await session.execute(stmt)
            article = result.scalar_one_or_none()
    except Exception as db_error:
        logger.warning(f"Q&A article lookup failed for {request.article_id}: {db_error}")

    # Build context from article or supplied fallback payload
    context_parts = []
    body_text = ""
    source_url = ""
    if article:
        if article.title:
            context_parts.append(f"Τίτλος: {article.title}")
        if article.summary:
            context_parts.append(f"Περίληψη: {article.summary}")
        body_text = article.body or ""
        source_url = article.source_url or ""
    elif request.article_context:
        title = request.article_context.get("title")
        summary = request.article_context.get("summary")
        body_text = request.article_context.get("body") or ""
        source_url = request.article_context.get("sourceUrl") or request.article_context.get("source_url") or ""
        published_at = request.article_context.get("publishedAt") or request.article_context.get("published_at")
        source = request.article_context.get("source")

        if title:
            context_parts.append(f"Τίτλος: {title}")
        if summary:
            context_parts.append(f"Περίληψη: {summary}")
        if source:
            context_parts.append(f"Πηγή δεδομένων: {source}")
        if published_at:
            context_parts.append(f"Ημερομηνία: {published_at}")
        if source_url:
            context_parts.append(f"Πηγή: {source_url}")

    if not context_parts:
        raise HTTPException(status_code=404, detail="Article not found")

    # Enrich short body from source URL
    enriched = await _enrich_article_body(source_url, body_text)
    if enriched != body_text:
        context_parts.append(f"Κείμενο: {enriched}")
    elif body_text:
        context_parts.append(f"Κείμενο: {body_text}")

    context = "\n\n".join(context_parts)

    # Truncate to avoid token limits
    max_context_chars = 20000
    if len(context) > max_context_chars:
        context = context[:max_context_chars] + "\n\n[Κείμενο περικόπηκε λόγω μήκους]"

    try:
        response = await openrouter_client.chat.completions.create(
            model=QA_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT_TEMPLATE},
                {"role": "user", "content": f"Άρθρο:\n{context}\n\nΕρώτηση: {request.question}"}
            ],
            temperature=0.2,
            max_tokens=2000
        )

        answer = response.choices[0].message.content or "Δεν ήταν δυνατή η δημιουργία απάντησης."

        return AskResponse(
            article_id=request.article_id,
            question=request.question,
            answer=answer.strip(),
            disclaimer="AI-generated answer based on this article. Verify at the original source."
        )

    except Exception as e:
        logger.error(f"Q&A failed for article {request.article_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Q&A processing failed: {str(e)}")
