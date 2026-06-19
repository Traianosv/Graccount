"""
Graccount Law Ingester — Downloads, extracts, and indexes Greek tax/accounting laws.

Processes:
  - HTML law pages (forin.gr, taxheaven.gr, opengov.gr)
  - PDF documents (aade.gr, dskil.gr, acci.gr, elib.aade.gr)
  - Wikimedia PDFs

Stores:
  - Full text in PostgreSQL `laws` table
  - Text chunks with vector embeddings in `law_chunks` table
"""

import asyncio
import hashlib
import io
import logging
import os
import re
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import AsyncSessionLocal
from app.db.models import Base

logger = logging.getLogger("graccount.law_ingester")

USER_AGENT = "Graccount-LawBot/1.0 (+https://graccount.gr)"

# ─── The 10 law URLs ───────────────────────────────────────
LAW_SOURCES = [
    {
        "url": "https://www.forin.gr/laws/law/16/forologia-eisodhmatos-epeigonta-metra-efarmoghs-tou-n-4046-2012-tou-n-4093-2012-kai-tou-n-4127-2013-kai-alles-diatakseis#!/?article=694",
        "title": "Νόμος 4172/2013 - Φορολογία Εισοδήματος (Κωδικοποίηση)",
        "type": "CODIFICATION",
        "reference": "4172/2013",
        "source": "Forin.gr",
    },
    {
        "url": "https://www.taxheaven.gr/law/4172/2013",
        "title": "Νόμος 4172/2013 - Κώδικας Φορολογίας Εισοδήματος",
        "type": "LAW",
        "reference": "4172/2013",
        "source": "Taxheaven.gr",
    },
    {
        "url": "https://www.opengov.gr/minfin/wp-content/uploads/downloads/2013/07/KODIKAS-FOROLOGIAS-EISODIMATOS.pdf",
        "title": "Κώδικας Φορολογίας Εισοδήματος (ΦΕΚ)",
        "type": "FEK",
        "reference": "ΚΦΕ 2013",
        "source": "OpenGov.gr",
    },
    {
        "url": "https://www.taxheaven.gr/pagesdata/1.ellinika%20logistika%20protypa%20%20-%20%CE%9D.%204308_2014%20-%20nea%20ekdosi%20-%20anagnostou.pdf",
        "title": "Ελληνικά Λογιστικά Πρότυπα - Ν. 4308/2014",
        "type": "LAW",
        "reference": "4308/2014",
        "source": "Taxheaven.gr",
    },
    {
        "url": "https://www.aade.gr/sites/default/files/2024-10/5104_2024_a58.pdf",
        "title": "ΦΕΚ A 58/2024 - Κώδικας Φορολογικής Διαδικασίας (Ν. 5104/2024)",
        "type": "FEK",
        "reference": "5104/2024",
        "source": "ΑΑΔΕ",
    },
    {
        "url": "https://www.dskil.gr/images/pdf/n4548.pdf",
        "title": "Νόμος 4548/2018 - Εταιρικό Δίκαιο",
        "type": "LAW",
        "reference": "4548/2018",
        "source": "DSKIL.gr",
    },
    {
        "url": "http://elib.aade.gr/elib/view?d=/gr/act/2012/4072",
        "title": "Νόμος 4072/2012 - Επιχειρηματικό Δίκαιο",
        "type": "LAW",
        "reference": "4072/2012",
        "source": "ΕΛΙΒ ΑΑΔΕ",
    },
    {
        "url": "https://acci.gr/wp-content/uploads/2022/01/N_F-2031412992.3190-kodikopoiimenos.pdf",
        "title": "Κωδικοποιημένος Νόμος Φορολογίας",
        "type": "CODIFICATION",
        "reference": "Κωδικοποίηση",
        "source": "ACCI.gr",
    },
    {
        "url": "http://elib.aade.gr/elib/view?d=/gr/act/2000/2859",
        "title": "Νόμος 2859/2000 - Κώδικας ΦΠΑ",
        "type": "LAW",
        "reference": "2859/2000",
        "source": "ΕΛΙΒ ΑΑΔΕ",
    },
    {
        "url": "https://upload.wikimedia.org/wikipedia/commons/0/0a/Regulation_%28EC%29_No_1606-2002_of_the_European_Parliament_and_of_the_Council_of_19_July_2002_on_the_application_of_international_accounting_standards_%28EUR_2002-1606%29.pdf",
        "title": "EU Regulation 1606/2002 - International Accounting Standards (IAS/IFRS)",
        "type": "REGULATION",
        "reference": "1606/2002",
        "source": "EUR-Lex via Wikimedia",
    },
]


def is_pdf_url(url: str) -> bool:
    return ".pdf" in url.lower()


async def download_content(url: str) -> tuple[Optional[str], Optional[str]]:
    """Download content from URL. Returns (text_content, content_type)."""
    timeout = 120.0 if is_pdf_url(url) else 30.0
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        try:
            response = await client.get(url, headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()

            if is_pdf_url(url) or "pdf" in content_type:
                return await extract_pdf_text(response.content), "pdf"

            html = response.text
            soup = BeautifulSoup(html, "html.parser")

            # Remove scripts, styles, nav, footer
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()

            text = soup.get_text(separator="\n", strip=True)
            text = re.sub(r"\n{3,}", "\n\n", text)
            text = re.sub(r"[ \t]+", " ", text)
            return text.strip()[:100000], "html"

        except Exception as e:
            logger.error(f"Failed to download {url}: {e}")
            return None, None


async def extract_pdf_text(pdf_content: bytes) -> Optional[str]:
    """Extract text from PDF using pdfplumber."""
    try:
        import pdfplumber
        text_parts = []
        with pdfplumber.open(io.BytesIO(pdf_content)) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
        full_text = "\n\n".join(text_parts)
        full_text = re.sub(r"\n{3,}", "\n\n", full_text)
        return full_text.strip()[:100000]
    except Exception as e:
        logger.error(f"PDF text extraction failed: {e}")
        return None


def chunk_text(text: str, max_chars: int = 2000, overlap: int = 200) -> list[str]:
    """Split text into overlapping chunks for embedding."""
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        # Try to break at a newline or period
        if end < len(text):
            break_at = max(
                text.rfind("\n\n", start, end),
                text.rfind(". ", start, end),
                text.rfind("\n", start, end),
            )
            if break_at > start + max_chars // 2:
                end = break_at + 1
        chunks.append(text[start:end].strip())
        start = end - overlap
    return chunks


async def ingest_law(source: dict):
    """Download, extract, chunk, and store a single law (own transaction)."""
    url = source["url"]
    logger.info(f"📥 Processing: {source['title']} ({url})")

    try:
        return await asyncio.wait_for(
            _do_ingest_law(source),
            timeout=180.0 if is_pdf_url(url) else 60.0
        )
    except asyncio.TimeoutError:
        logger.warning(f"⏱️  Timeout processing {source['title']}")
        return {"status": "error", "title": source["title"], "error": "Timeout"}
    except Exception as e:
        logger.error(f"Failed to ingest {source['title']}: {e}")
        return {"status": "error", "title": source["title"], "error": str(e)}


async def _do_ingest_law(source: dict):
    url = source["url"]

    async with AsyncSessionLocal() as session:
        # Check if already ingested by source_url
        from app.db.models import Law, LawChunk, LawTypeEnum

        stmt = select(Law).where(Law.source_url == url)
        existing = await session.execute(stmt)
        if existing.scalar_one_or_none():
            logger.info(f"⏭️  Already ingested: {source['title']}")
            return {"status": "skipped", "title": source["title"]}

        # Download
        text_content, content_type = await download_content(url)
        if not text_content or len(text_content) < 50:
            logger.warning(f"⚠️  No content extracted from {url}")
            return {"status": "error", "title": source["title"], "error": "No content"}

        # Map type string to enum
        type_map = {
            "LAW": LawTypeEnum.LAW,
            "FEK": LawTypeEnum.FEK,
            "CIRCULAR": LawTypeEnum.CIRCULAR,
            "MD": LawTypeEnum.MD,
            "REGULATION": LawTypeEnum.REGULATION,
            "CODIFICATION": LawTypeEnum.CODIFICATION,
        }
        law_type = type_map.get(source.get("type", "LAW"), LawTypeEnum.LAW)

        # Insert law
        law_id = f"law_{hashlib.md5(url.encode()).hexdigest()[:12]}"

        stmt = select(Law).where(Law.id == law_id)
        existing = await session.execute(stmt)
        if not existing.scalar_one_or_none():
            session.add(Law(
                id=law_id,
                title=source["title"],
                type=law_type,
                reference=source.get("reference", ""),
                source_url=url,
                source_name=source["source"],
                content=text_content,
                published_at=datetime.utcnow(),
                ingested_at=datetime.utcnow(),
            ))
            await session.commit()
            logger.info(f"✅ Stored: {source['title']} ({len(text_content)} chars)")

        # Chunk and store chunks
        chunks = chunk_text(text_content)
        for i, chunk_text_content in enumerate(chunks):
            stmt = select(LawChunk).where(LawChunk.law_id == law_id, LawChunk.index == i)
            existing = await session.execute(stmt)
            if not existing.scalar_one_or_none():
                session.add(LawChunk(
                    id=f"{law_id}_chunk_{i}",
                    law_id=law_id,
                    index=i,
                    content=chunk_text_content,
                    token_count=len(chunk_text_content.split()),
                ))
        await session.commit()

        # Update chunk count via raw SQL since the column name is camelCase
        from sqlalchemy import text
        await session.execute(
            text('UPDATE laws SET "chunkCount" = :count WHERE id = :id'),
            {"count": len(chunks), "id": law_id}
        )
        await session.commit()

        logger.info(f"📚  {len(chunks)} chunks created for {source['title']}")
        return {"status": "ingested", "title": source["title"], "chunks": len(chunks)}


async def ingest_all_laws():
    """Download and index all 10 law sources."""
    logger.info("═" * 60)
    logger.info("📜 Graccount Law Ingester - Starting")
    logger.info(f"📋 {len(LAW_SOURCES)} law sources to process")
    logger.info("═" * 60)

    results = []
    for source in LAW_SOURCES:
        try:
            result = await ingest_law(source)
            results.append(result)
        except Exception as e:
            logger.error(f"Failed to ingest {source['title']}: {e}")
            results.append({"status": "error", "title": source["title"], "error": str(e)})

    logger.info("═" * 60)
    logger.info("📊 Results:")
    for r in results:
        status_icon = "✅" if r["status"] == "ingested" else "⏭️" if r["status"] == "skipped" else "❌"
        details = f" ({r.get('chunks', 0)} chunks)" if r.get("chunks") else ""
        error_info = f" - {r.get('error', '')}" if r.get("error") else ""
        logger.info(f"  {status_icon} {r['title']}{details}{error_info}")
    logger.info("═" * 60)
    return results


def get_law_content_as_context(laws_text: Optional[str] = None) -> tuple[str, list[str]]:
    """Fetch stored law content for AI context. Returns (combined_context, source_list)."""
    return "", []  # Placeholder—will be used in the chat system prompt


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    asyncio.run(ingest_all_laws())


def get_law_content_as_context(laws_text: Optional[str] = None) -> tuple[str, list[str]]:
    return "", []


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    asyncio.run(ingest_all_laws())