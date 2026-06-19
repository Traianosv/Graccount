"""
Diavgeia Scraper — Greek Government Transparency Portal (Διαύγεια)
==================================================================
Fetches latest government decisions via the official OpenData API.
Covers ΦΕΚ, υπουργικές αποφάσεις, εγκυκλίους that accountants need.
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("graccount.scraper.diavgeia")

DIAVGEIA_API = os.getenv(
    "DIAVGEIA_API_URL",
    "https://diavgeia.gov.gr/luminapi/opendata",
)
FETCH_LIMIT = int(os.getenv("DIAVGEIA_FETCH_LIMIT", "10"))
REQUEST_TIMEOUT = int(os.getenv("DIAVGEIA_TIMEOUT", "15"))

DECISION_TYPES = ["Β.Λ.Φ.", "Γνωμοδότηση"]  # broad relevance filters
ACCOUNTING_KEYWORDS = [
    "ΦΠΑ", "φόρο", "φορολογ", "ΕΝΦΙΑ", "προθεσμία",
    "εγκύκλιο", "απόφαση", "ασφαλιστ", "εισφορ",
    "μισθό", "εργασία", "πληρωμή", "δαπάν",
    "ένταξη", "επιχορήγηση", "προϋπολογισμό",
    "tax", "VAT", "deadline", "subsidy",
]


def _generate_id(source: str, link: str) -> str:
    raw = f"dia_{source}_{link}"
    return f"dia_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def _parse_date(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def _has_keyword(text: str) -> bool:
    lower = text.lower()
    return any(kw.lower() in lower for kw in ACCOUNTING_KEYWORDS)


async def fetch_decisions_via_api() -> list[dict]:
    """Fetch latest Diavgeia decisions via the OpenData JSON API."""
    items: list[dict] = []
    date_from = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d")

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            url = f"{DIAVGEIA_API}/decisions"
            params = {
                "page": 1,
                "size": FETCH_LIMIT,
                "date_from": date_from,
            }
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                logger.warning(f"Diavgeia API returned {resp.status_code}")
                return await _fetch_via_html_fallback()

            data = resp.json()
            decisions = data.get("decisions") or data.get("items") or data.get("data") or []
            if not decisions:
                logger.info("Diavgeia API returned empty list, trying HTML fallback")
                return await _fetch_via_html_fallback()

            for dec in decisions:
                ada = dec.get("ada") or dec.get("id") or ""
                title = dec.get("title") or dec.get("subject") or ""
                summary = dec.get("summary") or dec.get("purpose") or ""
                body = dec.get("abstract") or dec.get("content") or title
                link = dec.get("url") or dec.get("documentUrl") or f"https://diavgeia.gov.gr/decisions/{ada}"
                published = dec.get("submissionTimestamp") or dec.get("publishDate") or dec.get("date")

                items.append({
                    "external_id": _generate_id("api", ada or link),
                    "title": _html_to_text(title) or "Διαύγεια Απόφαση",
                    "summary": _html_to_text(summary) if summary else None,
                    "body": _html_to_text(body) if body else "",
                    "source_url": link,
                    "source": "DIAVGEIA",
                    "published_at": _parse_date(published),
                    "priority": "STRUCTURAL",
                    "status": "PENDING",
                })
    except Exception as e:
        logger.warning(f"Diavgeia API scrape failed: {e}, trying HTML fallback")
        return await _fetch_via_html_fallback()

    return items


async def _fetch_via_html_fallback() -> list[dict]:
    """Fallback: scrape the Diavgeia search results page."""
    items: list[dict] = []
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(
                "https://diavgeia.gov.gr/decisions/search",
                params={"page": 1, "size": FETCH_LIMIT},
            )
            if resp.status_code != 200:
                logger.warning(f"Diavgeia HTML fallback returned {resp.status_code}")
                return []

            soup = BeautifulSoup(resp.text, "html.parser")
            rows = soup.select("table.table tbody tr, .decision-item, .result-item")
            for row in rows[:FETCH_LIMIT]:
                try:
                    link_el = row.select_one("a[href]")
                    if not link_el:
                        continue
                    href = link_el.get("href", "")
                    full_url = href if href.startswith("http") else f"https://diavgeia.gov.gr{href}"
                    title = link_el.get_text(strip=True) or "Διαύγεια Απόφαση"

                    date_el = row.select_one(".date, .submission-date, td:nth-child(2)")
                    published = _parse_date(date_el.get_text(strip=True)) if date_el else None

                    items.append({
                        "external_id": _generate_id("html", full_url),
                        "title": title,
                        "summary": None,
                        "body": title,
                        "source_url": full_url,
                        "source": "DIAVGEIA",
                        "published_at": published,
                        "priority": "INFORMATIONAL",
                        "status": "PENDING",
                    })
                except Exception as e:
                    logger.debug(f"Diavgeia HTML row error: {e}")
                    continue
    except Exception as e:
        logger.warning(f"Diavgeia HTML fallback failed: {e}")

    return items


async def scrape() -> list[dict]:
    """Main entry point: fetch latest Diavgeia decisions."""
    logger.info("Scraping Diavgeia decisions...")
    items = await fetch_decisions_via_api()

    filtered = [i for i in items if _has_keyword(i["title"] + " " + (i["summary"] or ""))]
    if not filtered:
        filtered = items

    for item in filtered:
        logger.info(f"  diavgeia: {item['title'][:60]}...")
    return filtered
