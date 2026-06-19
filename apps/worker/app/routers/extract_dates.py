"""Date Extraction router — OpenRouter Function Calling (PRD §4.2)."""

import os
import json
import logging
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

logger = logging.getLogger("graccount.extract_dates")

router = APIRouter()

openrouter_client = AsyncOpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
    default_headers={
        "HTTP-Referer": "https://graccount.gr",
        "X-Title": "Graccount - Digital Compliance Assistant",
    },
)

EXTRACT_MODEL = os.getenv("EXTRACT_MODEL", "openrouter/owl-alpha")


class ExtractDatesRequest(BaseModel):
    article_id: str
    body: str = Field(..., description="The article text to extract dates from")


class ExtractedDate(BaseModel):
    date: datetime
    kind: str = Field(..., description="OPENING, CLOSING, or IMPLEMENTATION")
    label: Optional[str] = Field(default=None, description="Human-readable label in Greek")


class ExtractDatesResponse(BaseModel):
    article_id: str
    dates: list[ExtractedDate]


DATE_EXTRACTION_PROMPT = """You are a Greek tax and legal deadline extraction expert.
Analyze the text and extract all important dates related to:
- OPENING: Start dates for submissions, registrations, applications
- CLOSING: Deadline dates for submissions, payments, declarations (προθεσμία, έως, μέχρι)
- IMPLEMENTATION: Dates when new rules/laws take effect (ισχύει από, σε ισχύ από)

Return ONLY valid JSON with this structure:
{"dates": [{"date": "YYYY-MM-DD", "kind": "OPENING|CLOSING|IMPLEMENTATION", "label": "description in Greek"}]}

Be thorough - look for Greek date patterns like 'έως 30 Ιουνίου', 'προθεσμία μέχρι', 'ισχύει από', 'από 1ης Ιανουαρίου', etc."""

# Greek month name mapping
GREEK_MONTHS = {
    'Ιανουαρίου': 1, 'Φεβρουαρίου': 2, 'Μαρτίου': 3,
    'Απριλίου': 4, 'Μαΐου': 5, 'Ιουνίου': 6,
    'Ιουλίου': 7, 'Αυγούστου': 8, 'Σεπτεμβρίου': 9,
    'Οκτωβρίου': 10, 'Νοεμβρίου': 11, 'Δεκεμβρίου': 12,
    'Ιαν': 1, 'Φεβ': 2, 'Μαρ': 3, 'Απρ': 4,
    'Μαΐ': 5, 'Ιουν': 6, 'Ιουλ': 7, 'Αυγ': 8,
    'Σεπ': 9, 'Οκτ': 10, 'Νοε': 11, 'Δεκ': 12,
}

# Greek number words to digits
GREEK_NUMBERS = {
    'πρώτη': 1, 'δεύτερη': 2, 'τρίτη': 3, 'τέταρτη': 4, 'πέμπτη': 5,
    'έκτη': 6, 'έβδομη': 7, 'όγδοη': 8, 'ένατη': 9, 'δέκατη': 10,
    'πρώτο': 1, 'δεύτερο': 2, 'τρίτο': 3,
}


def parse_greek_date(text: str) -> Optional[datetime]:
    """Parse Greek date formats into datetime."""
    # Remove ordinal suffixes
    text = re.sub(r'(?<=\d)(η|ης|ου|ες|ων)', '', text)

    # Direct ISO format
    try:
        return datetime.fromisoformat(text.replace('Z', ''))
    except:
        pass

    # Greek format: "30 Ιουνίου 2026" or "30η Ιουνίου 2026"
    pattern = r'(\d{1,2})\s*(?:η|ης|ου)?\s*(' + '|'.join(GREEK_MONTHS.keys()) + r')\s*(\d{4})'
    match = re.search(pattern, text)
    if match:
        day, month_name, year = int(match.group(1)), match.group(2), int(match.group(3))
        month = GREEK_MONTHS.get(month_name)
        if month:
            try:
                return datetime(year, month, day)
            except:
                pass

    # Greek: "1η Ιουνίου" (implicit current year)
    pattern2 = r'(\d{1,2})\s*(?:η|ης|ου)?\s*(' + '|'.join(GREEK_MONTHS.keys()) + r')'
    match = re.search(pattern2, text)
    if match:
        day, month_name = int(match.group(1)), match.group(2)
        month = GREEK_MONTHS.get(month_name)
        if month:
            try:
                year = datetime.now().year
                return datetime(year, month, day)
            except:
                pass

    return None


async def extract_dates_with_llm(body: str) -> list[dict]:
    """Use OpenRouter to extract dates from legal text."""
    try:
        response = await openrouter_client.chat.completions.create(
            model=EXTRACT_MODEL,
            messages=[
                {"role": "system", "content": DATE_EXTRACTION_PROMPT},
                {"role": "user", "content": f"Extract dates from:\n\n{body[:8000]}"}
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=1000
        )

        content = response.choices[0].message.content
        if content:
            result = json.loads(content)
            return result.get("dates", [])
    except Exception as e:
        logger.error(f"OpenRouter API error for date extraction: {e}")

    return []


@router.post("/", response_model=ExtractDatesResponse)
async def extract_dates(request: ExtractDatesRequest):
    """
    Uses OpenRouter LLM to identify dates in legal text
    and classify them as Opening, Closing, or Implementation events.
    """
    if not request.body or len(request.body.strip()) < 20:
        raise HTTPException(status_code=400, body="Article body too short to extract dates")

    logger.info(f"📅 Extracting dates from article {request.article_id}")

    try:
        raw_dates = await extract_dates_with_llm(request.body)

        extracted_dates = []
        for d in raw_dates:
            date_str = d.get("date", "")
            parsed_date = parse_greek_date(date_str)
            if not parsed_date:
                try:
                    parsed_date = datetime.fromisoformat(date_str.replace('Z', ''))
                except:
                    logger.warning(f"Could not parse date: {date_str}")
                    continue

            extracted_dates.append(ExtractedDate(
                date=parsed_date,
                kind=d.get("kind", "IMPLEMENTATION"),
                label=d.get("label")
            ))

        return ExtractDatesResponse(article_id=request.article_id, dates=extracted_dates)

    except Exception as e:
        logger.error(f"Date extraction failed for {request.article_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Date extraction failed: {str(e)}")
