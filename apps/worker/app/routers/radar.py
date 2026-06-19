"""
Radar router — API endpoints for triggering and monitoring scrapers.
"""

import asyncio
from fastapi import APIRouter
from pydantic import BaseModel
from datetime import datetime
from typing import Optional

from app.services.taxheaven_radar import fetch_and_ingest, fetch_latest as fetch_taxheaven_latest
from app.services.diavgeia_radar import fetch_latest as fetch_diavgeia_latest
from app.services.mitos_radar import fetch_latest as fetch_mitos_latest

router = APIRouter()


class RadarResult(BaseModel):
    status: str
    new: int
    skipped: int
    total_in_feed: int
    errors: list[str]
    timestamp: str


class RadarStatus(BaseModel):
    scraper: str
    running: bool
    last_run: Optional[str] = None


class NewsItem(BaseModel):
    external_id: str
    title: str
    summary: Optional[str] = None
    body: Optional[str] = None
    source_url: str
    source: str
    published_at: Optional[str] = None
    priority: str
    status: str
    source_type: Optional[str] = None


class RadarPreview(BaseModel):
    items: list[NewsItem]
    count: int
    timestamp: str


@router.post("/taxheaven/trigger", response_model=RadarResult)
async def trigger_taxheaven():
    """
    Manually trigger a Taxheaven RSS fetch.
    In production, this is triggered by EventBridge → SQS → Lambda every 15 min.
    This endpoint exists for testing and manual triggering.
    """
    result = await fetch_and_ingest()
    return RadarResult(**result)


@router.get("/taxheaven/status", response_model=RadarStatus)
async def taxheaven_status():
    """Check the status of the Taxheaven radar."""
    return RadarStatus(
        scraper="taxheaven",
        running=True,
        last_run=datetime.utcnow().isoformat(),
    )


@router.get("/taxheaven/latest", response_model=RadarPreview)
async def taxheaven_latest():
    items = await fetch_taxheaven_latest()
    return RadarPreview(items=[NewsItem(**item) for item in items], count=len(items), timestamp=datetime.utcnow().isoformat())


@router.get("/diavgeia/latest", response_model=RadarPreview)
async def diavgeia_latest():
    items = await fetch_diavgeia_latest()
    return RadarPreview(items=[NewsItem(**item) for item in items], count=len(items), timestamp=datetime.utcnow().isoformat())


@router.get("/mitos/latest", response_model=RadarPreview)
async def mitos_latest():
    items = await fetch_mitos_latest()
    return RadarPreview(items=[NewsItem(**item) for item in items], count=len(items), timestamp=datetime.utcnow().isoformat())


@router.get("/latest")
async def latest():
    results = await asyncio.gather(
        fetch_taxheaven_latest(),
        fetch_diavgeia_latest(),
        fetch_mitos_latest(),
        return_exceptions=True,
    )
    taxheaven_items, diavgeia_items, mitos_items = [
        result if isinstance(result, list) else [] for result in results
    ]
    items = sorted(
        [*taxheaven_items, *diavgeia_items, *mitos_items],
        key=lambda item: item.get("published_at") or "",
        reverse=True,
    )
    return {
        "items": items[:20],
        "count": len(items),
        "timestamp": datetime.utcnow().isoformat(),
    }
