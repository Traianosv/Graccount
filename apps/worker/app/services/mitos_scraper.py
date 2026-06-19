"""
Mitos Scraper — Greek Business Registry (Γ.Ε.ΜΗ./Μίτος)
========================================================
Fetches latest business registry announcements, company filings,
and legal notices relevant to accountants.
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

logger = logging.getLogger("graccount.scraper.mitos")

MITOS_API_URL = os.getenv("MITOS_API_URL", "https://www.businessregistry.gr/public/api")
FETCH_LIMIT = int(os.getenv("MITOS_FETCH_LIMIT", "10"))
REQUEST_TIMEOUT = int(os.getenv("MITOS_TIMEOUT", "15"))

ACCOUNTING_KEYWORDS = [
    "ΦΠΑ", "φόρο", "φορολογ", "μετοχ", "αύξηση", "μείωση",
    "συγχώνευ", "εξαγορ", "λύση", "εκκαθάρι", "πτώχευσ",
    "μετατροπ", "διάσπασ", "εταιρ", "ΑΕ", "ΕΠΕ", "ΙΚΕ",
    "διορισμό", "παραίτησ", "υποκατάστημ", "υποκατάστ",
    "ισολογισμό", "αποτελέσμα", "κέρδη", "ζημί",
    "προϋπολογισμό", "απογραφή", "αποθέμα",
]


def _generate_id(source: str, link: str) -> str:
    raw = f"mit_{source}_{link}"
    return f"mit_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def _parse_date(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip()


def _has_keyword(text: str) -> bool:
    lower = text.lower()
    return any(kw.lower() in lower for kw in ACCOUNTING_KEYWORDS)


async def scrape() -> list[dict]:
    """Fetch latest Mitos business registry announcements."""
    logger.info("Scraping Mitos business registry...")
    items: list[dict] = []

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
            # Try search for recent publications
            payload = {
                "page": 1,
                "size": FETCH_LIMIT,
                "sort": "submissionDate,desc",
            }
            resp = await client.post(
                f"{MITOS_API_URL}/publications/search",
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )

            if resp.status_code == 200:
                data = resp.json()
                records = data if isinstance(data, list) else data.get("content", data.get("data", data.get("items", [])))
                for rec in records[:FETCH_LIMIT]:
                    try:
                        title = _clean_text(rec.get("title") or rec.get("publicationTitle") or "")
                        summary = _clean_text(rec.get("summary") or rec.get("description") or rec.get("purpose") or "")
                        body = rec.get("body") or rec.get("text") or rec.get("content") or summary or title
                        link = rec.get("url") or rec.get("publicationUrl") or \
                               f"https://www.businessregistry.gr/publicity/{rec.get('id', '')}"
                        published = _parse_date(
                            rec.get("submissionDate") or rec.get("publishDate") or rec.get("publicationDate")
                        )

                        items.append({
                            "external_id": _generate_id("api", rec.get("id", "") or link),
                            "title": title or "Ανακοίνωση Γ.Ε.ΜΗ.",
                            "summary": summary if summary else None,
                            "body": _clean_text(body)[:8000] if body else "",
                            "source_url": link,
                            "source": "MITOS",
                            "published_at": published,
                            "priority": "INFORMATIONAL",
                            "status": "PENDING",
                        })
                    except Exception as e:
                        logger.debug(f"Mitos row error: {e}")
                        continue
            else:
                logger.info(f"Mitos API returned {resp.status_code}, trying HTML fallback")
                items = await _scrape_html_fallback(client)
    except Exception as e:
        logger.warning(f"Mitos API failed: {e}, trying HTML fallback")
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, follow_redirects=True) as client:
            items = await _scrape_html_fallback(client)

    filtered = [i for i in items if _has_keyword(i["title"] + " " + (i["summary"] or ""))]
    if not filtered:
        filtered = items

    for item in filtered:
        logger.info(f"  mitos: {item['title'][:60]}...")
    return filtered


async def _scrape_html_fallback(client: httpx.AsyncClient) -> list[dict]:
    """Fallback to scraping the business registry announcements page."""
    items: list[dict] = []
    try:
        resp = await client.get("https://www.businessregistry.gr/publicity/announcements")
        if resp.status_code != 200:
            return items

        soup = BeautifulSoup(resp.text, "html.parser")
        for row in soup.select("table tbody tr, .announcement-item, .publication-item")[:FETCH_LIMIT]:
            try:
                link_el = row.select_one("a[href]")
                if not link_el:
                    continue
                href = link_el.get("href", "")
                full_url = href if href.startswith("http") else f"https://www.businessregistry.gr{href}"
                title = _clean_text(link_el.get_text(strip=True) or "Ανακοίνωση Γ.Ε.ΜΗ.")

                date_el = row.select_one(".date, .submission-date, td:nth-child(2)")
                published = _parse_date(_clean_text(date_el.get_text(strip=True))) if date_el else None

                items.append({
                    "external_id": _generate_id("html", full_url),
                    "title": title,
                    "summary": None,
                    "body": title,
                    "source_url": full_url,
                    "source": "MITOS",
                    "published_at": published,
                    "priority": "INFORMATIONAL",
                    "status": "PENDING",
                })
            except Exception:
                continue
    except Exception as e:
        logger.warning(f"Mitos HTML fallback failed: {e}")
    return items
