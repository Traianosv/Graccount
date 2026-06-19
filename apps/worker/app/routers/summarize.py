"""Summarization router — OpenRouter/OpenAI summarization (PRD §4.2 The Interpreter)."""

import os
import json
import logging
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

logger = logging.getLogger("graccount.summarize")

router = APIRouter()

# Initialize OpenRouter client (OpenAI-compatible)
openrouter_client = AsyncOpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    default_headers={
        "HTTP-Referer": "https://graccount.gr",
        "X-Title": "Graccount - Digital Compliance Assistant",
    },
)

SUMMARIZE_MODEL = os.getenv("SUMMARIZE_MODEL", "openrouter/owl-alpha")


class SummarizeRequest(BaseModel):
    article_id: str
    body: str = Field(..., description="The article text to summarize")


class SummarizeResponse(BaseModel):
    article_id: str
    subject: str = Field(..., description="10-word summary")
    action_required: list[str] = Field(default_factory=list, description="Bullet points of specific steps")
    affected_parties: list[str] = Field(default_factory=list, description="e.g. ['Freelancers', 'SA Companies']")
    priority: str = Field(..., description="URGENT, STRUCTURAL, or INFORMATIONAL")
    disclaimer: str = Field(default="AI-generated summary. Verify at the original source.")


SYSTEM_PROMPT = """You are a Greek legal and tax expert AI assistant for accountants. 
Your task is to analyze regulatory content and produce structured JSON summaries.

For each article, you MUST output valid JSON with these fields:
1. **subject**: A 10-word summary of the main topic (in Greek)
2. **action_required**: Array of bullet points of specific steps accountants must take (in Greek)
3. **affected_parties**: Array of who this applies to (e.g., "Freelancers", "SA Companies", "All Businesses", "HORECA")
4. **priority**: One of "URGENT" (deadlines within 7 days), "STRUCTURAL" (tax rate/core law changes), or "INFORMATIONAL" (general news)

Always respond in Greek where appropriate. Only output valid JSON, no markdown."""


async def call_llm(body: str) -> dict:
    """Call OpenRouter LLM with structured output for summarization."""
    try:
        response = await openrouter_client.chat.completions.create(
            model=SUMMARIZE_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Analyze the following article:\n\n{body[:8000]}"}
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=2000
        )

        content = response.choices[0].message.content
        if content:
            return json.loads(content)
    except Exception as e:
        logger.error(f"OpenRouter API error: {e}")

    return {
        "subject": body[:100] + "..." if len(body) > 100 else body,
        "action_required": ["Η αυτόματη επεξεργασία απέτυχε - συμβουλευτείτε την αρχική πηγή"],
        "affected_parties": ["All"],
        "priority": "INFORMATIONAL"
    }


@router.post("/", response_model=SummarizeResponse)
async def summarize_article(request: SummarizeRequest):
    """
    Uses OpenRouter LLM to produce structured summaries per PRD §4.2:
    - Subject (10-word summary)
    - Action Required (bullet points)
    - Affected Parties (who does this apply to)
    - Priority classification

    PRD §9: Always include disclaimer and link to original source.
    """
    if not request.body or len(request.body.strip()) < 10:
        raise HTTPException(status_code=400, detail="Article body too short to summarize")

    logger.info(f"📝 Summarizing article {request.article_id}")

    try:
        result = await call_llm(request.body)

        return SummarizeResponse(
            article_id=request.article_id,
            subject=result.get("subject", "Summary unavailable"),
            action_required=result.get("action_required", []),
            affected_parties=result.get("affected_parties", ["All"]),
            priority=result.get("priority", "INFORMATIONAL"),
            disclaimer="AI-generated summary. Verify at the original source."
        )
    except Exception as e:
        logger.error(f"Summarization failed for {request.article_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Summarization failed: {str(e)}")


@router.post("/batch", response_model=list[SummarizeResponse])
async def summarize_batch(requests: list[SummarizeRequest]):
    """Process multiple articles in a single request."""
    results = []
    for req in requests:
        try:
            result = await summarize_article(req)
            results.append(result)
        except Exception as e:
            logger.error(f"Batch item failed: {e}")
            results.append(SummarizeResponse(
                article_id=req.article_id,
                subject="Summary failed",
                action_required=[],
                affected_parties=[],
                priority="INFORMATIONAL",
                disclaimer="AI processing failed"
            ))
    return results
