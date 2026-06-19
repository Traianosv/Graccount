import os
import json
import logging
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

logger = logging.getLogger("graccount.ai_pipeline")

openrouter_client = AsyncOpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    default_headers={
        "HTTP-Referer": "https://graccount.gr",
        "X-Title": "Graccount - Digital Compliance Assistant",
    },
)

PIPELINE_MODEL = os.getenv("PIPELINE_MODEL", "openrouter/owl-alpha")


class ArticleAnalysis(BaseModel):
    title_short: str = Field(description="A 10-word summary in Greek of the circular's main topic.")
    category: str = Field(description="Exactly one of: Tax, Labor, Corporate, or Subsidies.")
    action_points: list[str] = Field(description="Specific, actionable steps an accountant must take (in Greek).")
    deadline_date: Optional[str] = Field(default=None, description="Deadline date in YYYY-MM-DD or null.")
    affected_parties: list[str] = Field(description="Business types affected (e.g., Ελεύθεροι Επαγγελματίες, ΙΚΕ, ΑΕ)")
    priority: str = Field(description="One of: URGENT, STRUCTURAL, INFORMATIONAL")


PIPELINE_SYSTEM_PROMPT = """You are an expert Greek accountant and legal compliance analyst.
Your task is to analyze government circulars and extract crucial information.

Output valid JSON with these fields:
- title_short: 10-word summary in Greek
- category: one of Tax, Labor, Corporate, or Subsidies
- action_points: array of specific actions in Greek
- deadline_date: ISO date (YYYY-MM-DD) or null
- affected_parties: array of affected entity types
- priority: URGENT (deadline within 7 days), STRUCTURAL (law changes), or INFORMATIONAL

Only output valid JSON, no markdown."""


async def analyze_circular(text_content: str) -> dict:
    """Analyze Greek government circular using OpenRouter LLM."""
    try:
        response = await openrouter_client.chat.completions.create(
            model=PIPELINE_MODEL,
            messages=[
                {"role": "system", "content": PIPELINE_SYSTEM_PROMPT},
                {"role": "user", "content": f"Analyze the following government circular:\n\n{text_content[:8000]}\n\nCurrent date: {datetime.now().strftime('%Y-%m-%d')}"}
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=2000
        )

        content = response.choices[0].message.content
        if content:
            return json.loads(content)
    except Exception as e:
        logger.error(f"AI Pipeline error: {e}")

    return {
        "title_short": "Analysis failed",
        "category": "Tax",
        "action_points": [],
        "deadline_date": None,
        "affected_parties": ["All"],
        "priority": "INFORMATIONAL"
    }
