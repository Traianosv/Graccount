"""
Diavgeia Radar — Transparency Portal API
==========================================
Monitors official circulars (Εγκύκλιοι) and ministerial decisions.
API: https://diavgeia.gov.gr/

Filters by keywords: "VAT", "Extension", "Deadline", "ΦΠΑ", "Παράταση", etc.

Usage:
  python -m app.services.diavgeia_radar
  Or triggered via /radar/diavgeia/trigger
"""

import asyncio
import hashlib
import logging
import os
from datetime import datetime, timezone
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.db.models import Article, ArticleSource, ArticleStatus, ArticlePriority

logger = logging.getLogger("graccount.radar.diavgeia")

# Diavgeia API configuration
DIAVGEIA_API_URL = os.getenv("DIAVGEIA_API_URL", "https://diavgeia.gov.gr/api/v2")
DIAVGEIA_SEARCH_URL = f"{DIAVGEIA_API_URL}/search"
FETCH_INTERVAL_SECONDS = 30 * 60  # 30 minutes
USER_AGENT = "Graccount-Diavgeia-Radar/1.0 (+https://graccount.gr)"

# Accounting/tax relevant keywords for filtering
ACCOUNTING_KEYWORDS = [
    # Greek
    "ΦΠΑ", "Φόρος Προστιθέμενης Αξίας", "Παράταση", "Προθεσμία",
    "Εγκύκλιος", "Υπουργική Απόφαση", "Νόμος", "Νομοθεσία",
    "Ασφαλιστικό", "Εργασία", "Μισθολογικό", "Τακτικές Προσλήψεις",
    "ΕΝΦΙΑ", "Ειδικός Φόρος Ακινήτων", "Φορολογία", "Δήλωση",
    "Υποβολή", "Καταβολή", "Πληρωμή", "Ρύθμιση", "Τμήμα",
    # English equivalents
    "VAT", "tax", "deadline", "extension", "ministerial decision",
    "labor", "insurance", "social security"
]


def extract_external_id(decision_id: str) -> str:
    """Create stable external ID from Diavgeia decision ID."""
    return f"dgv_{hashlib.sha256(decision_id.encode()).hexdigest()[:16]}"


def is_accounting_relevant(title: str, summary: str = "") -> bool:
    """Check if the decision is relevant to accounting/ taxation."""
    content = f"{title} {summary}".lower()
    return any(kw.lower() in content for kw in ACCOUNTING_KEYWORDS)


async def fetch_diavgeia_updates() -> dict:
    """
    Fetch recent decisions from Diavgeia.
    Uses the Diavgeia open API.
    """
    logger.info("🔍 Fetching Diavgeia decisions...")

    new_count = 0
    skipped_count = 0
    errors = []
    total_entries = 0

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            # Try Diavgeia API - search for recent decisions
            # Note: The actual API may have different endpoints
            response = await client.get(
                DIAVGEIA_SEARCH_URL,
                headers={"User-Agent": USER_AGENT},
                params={
                    "q": " OR ".join(ACCOUNTING_KEYWORDS[:5]),  # Search for relevant keywords
                    "size": 50,
                    "from": 0,
                    "sort": "publicationDate,desc"
                }
            )

            if response.status_code != 200:
                raise Exception(f"Diavgeia API returned {response.status_code}")

            data = response.json()
            decisions = data.get("results", []) if isinstance(data, dict) else []
            total_entries = len(decisions)

        except Exception as e:
            # Fallback: Try scraping
            logger.warning(f"Diavgeia API not available ({e}), checking HTML fallback")
            
            # Try to scrape the main decision page
            try:
                response = await client.get(
                    "https://diavgeia.gov.gr/",
                    headers={"User-Agent": USER_AGENT},
                )
                
                if response.status_code == 200:
                    soup = BeautifulSoup(response.text, "html.parser")
                    # Simplified fallback - just get decision links
                    decisions = []
                    for link in soup.find_all("a", href=True)[:20]:
                        if "/decision/" in link.get("href", ""):
                            decisions.append({
                                "title": link.get_text(strip=True),
                                "url": link.get("href")
                            })
                    total_entries = len(decisions)
                else:
                    raise Exception(f"Diavgeia unavailable: {response.status_code}")
            except Exception as e2:
                logger.error(f"Diavgeia fallback also failed: {e2}")
                return {"status": "error", "error": str(e2), "new": 0}

    logger.info(f"📡 Received {total_entries} decisions from Diavgeia")

    async with AsyncSessionLocal() as session:
        for decision in decisions:
            try:
                # Extract decision info
                url = decision.get("url") or decision.get("url") or ""
                if not url:
                    if decision.get("id"):
                        url = f"https://diavgeia.gov.gr/decision/{decision['id']}"
                    else:
                        skipped_count += 1
                        continue

                external_id = extract_external_id(decision.get("id", url))

                # Check for existing
                existing = await session.execute(
                    select(Article.id).where(Article.external_id == external_id)
                )
                if existing.scalar_one_or_none() is not None:
                    skipped_count += 1
                    continue

                title = decision.get("title", "Diavgeia Decision")
                summary = decision.get("summary", "") or decision.get("description", "")
                
                # Filter by relevance
                if not is_accounting_relevant(title, summary):
                    skipped_count += 1
                    continue

                # Parse date
                published_at = None
                date_str = decision.get("publicationDate") or decision.get("date")
                if date_str:
                    try:
                        published_at = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    except:
                        try:
                            published_at = datetime.strptime(date_str, "%Y-%m-%d")
                        except:
                            pass

                # Create article
                article = Article(
                    id=f"cuid_{external_id}",
                    external_id=external_id,
                    title=title[:500],
                    summary=summary[:500] if summary else None,
                    body=decision.get("fullText", "").decode() if isinstance(decision.get("fullText"), bytes) else decision.get("fullText", ""),
                    source_url=url,
                    source=ArticleSource.DIAVGEIA,
                    priority=ArticlePriority.STRUCTURAL,  # Usually structural changes
                    status=ArticleStatus.PENDING,
                    published_at=published_at,
                    scraped_at=datetime.now(timezone.utc),
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )

                session.add(article)
                new_count += 1
                logger.info(f"✅ New Diavgeia decision: {title[:60]}...")

            except Exception as e:
                error_msg = f"Error processing decision: {e}"
                logger.error(error_msg)
                errors.append(error_msg)
                continue

        if new_count > 0:
            await session.commit()
            logger.info(f"💾 Committed {new_count} new Diavgeia decisions")

    result = {
        "status": "success",
        "new": new_count,
        "skipped": skipped_count,
        "total_in_feed": total_entries,
        "errors": errors,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    logger.info(f"📊 Diavgeia Radar: {new_count} new, {skipped_count} skipped")
    return result


async def fetch_latest(limit: int = 10) -> list[dict]:
    """Fetch recent Diavgeia entries without persisting them."""
    items: list[dict] = []

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        try:
            response = await client.get(
                DIAVGEIA_SEARCH_URL,
                headers={"User-Agent": USER_AGENT},
                params={
                    "q": " OR ".join(ACCOUNTING_KEYWORDS[:5]),
                    "size": max(limit, 10),
                    "from": 0,
                    "sort": "publicationDate,desc"
                }
            )
            response.raise_for_status()
            data = response.json()
            decisions = data.get("results", []) if isinstance(data, dict) else []
        except Exception as exc:
            logger.warning(f"Diavgeia preview API unavailable ({exc}), checking HTML fallback")
            response = await client.get(
                "https://diavgeia.gov.gr/",
                headers={"User-Agent": USER_AGENT},
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            decisions = []
            for link in soup.find_all("a", href=True)[:20]:
                if "/decision/" in link.get("href", ""):
                    decisions.append({
                        "title": link.get_text(strip=True),
                        "url": link.get("href"),
                    })

    for decision in decisions:
        if len(items) >= limit:
            break

        url = decision.get("url") or ""
        if not url and decision.get("id"):
            url = f"https://diavgeia.gov.gr/decision/{decision['id']}"
        if not url:
            continue

        title = decision.get("title", "Diavgeia Decision")
        summary = decision.get("summary", "") or decision.get("description", "")
        if not is_accounting_relevant(title, summary):
            continue

        published_at = None
        date_str = decision.get("publicationDate") or decision.get("date")
        if date_str:
            try:
                published_at = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            except Exception:
                try:
                    published_at = datetime.strptime(date_str, "%Y-%m-%d")
                except Exception:
                    published_at = None

        body = decision.get("fullText", "")
        if isinstance(body, bytes):
            body = body.decode()

        items.append({
            "external_id": extract_external_id(decision.get("id", url)),
            "title": title[:500],
            "summary": summary[:500] if summary else None,
            "body": body or summary,
            "source_url": url,
            "source": "DIAVGEIA",
            "published_at": published_at.isoformat() if published_at else None,
            "priority": "STRUCTURAL",
            "status": "PENDING",
            "source_type": "decision",
        })

    return items


async def run_radar_loop():
    """Continuous loop for Diavgeia radar."""
    logger.info(f"🛰️  Diavgeia Radar started (interval: {FETCH_INTERVAL_SECONDS}s)")

    while True:
        try:
            result = await fetch_diavgeia_updates()
            logger.info(f"Diavgeia cycle result: {result}")
        except Exception as e:
            logger.error(f"Diavgeia radar cycle failed: {e}")

        await asyncio.sleep(FETCH_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    asyncio.run(run_radar_loop())
