"""
Graccount Law RAG - LightRAG-backed legal knowledge base.

The Ask AI page must answer only from the configured law PDFs. This module
extracts those PDFs, indexes them with HKUDS LightRAG, and exposes one singleton
for chat queries.
"""

from __future__ import annotations

import asyncio
import ast
import hashlib
import importlib.abc
import importlib.machinery
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pdfplumber
from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv(override=True)

logger = logging.getLogger("graccount.law_rag")

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "lightrag"
DATA_DIR = Path(os.getenv("LIGHTRAG_WORKING_DIR", str(DEFAULT_DATA_DIR)))
MANIFEST_FILE = DATA_DIR / "attached_laws_manifest.json"
LOCAL_INDEX_FILE = DATA_DIR / "attached_laws_local_index.json"
ARTICLES_INDEX_FILE = DATA_DIR / "articles_rag_index.json"

LAW_PDF_PATHS = [
    Path("/Users/traianos/Documents/LAWS/KODIKAS-FOROLOGIAS-EISODIMATOS.pdf"),
    Path("/Users/traianos/Documents/LAWS/N_F-2031412992.3190-kodikopoiimenos.pdf"),
    Path("/Users/traianos/Documents/LAWS/Regulation_(EC)_No_1606-2002_of_the_European_Parliament_and_of_the_Council_of_19_July_2002_on_the_application_of_international_accounting_standards_(EUR_2002-1606).pdf"),
    Path("/Users/traianos/Documents/LAWS/Κώδικας-Φορολογίας-Εισοδήματος.pdf"),
    Path("/Users/traianos/Documents/LAWS/ΝΟΜΟΣ 4172_2013.pdf"),
    Path("/Users/traianos/Documents/LAWS/Νόμος 5297_2026 - ΦΕΚ 64_Α_28-4-2026 - ΕΠΙΧΕΙΡΗΣΕΙΣ.pdf"),
]

DEFAULT_QUERY_PROMPT = """Απάντησε στα Ελληνικά, αυστηρά και μόνο με βάση τα νομικά κείμενα που ανακτήθηκαν από τη βάση LightRAG.
Αν τα ανακτημένα κείμενα δεν επαρκούν για ασφαλή απάντηση, πες: "Η βάση νομικών κειμένων δεν περιέχει επαρκείς πληροφορίες για αυτό το θέμα."
Μην χρησιμοποιείς γενική γνώση ή υποθέσεις. Να αναφέρεις τον τίτλο του σχετικού εγγράφου και, όπου υπάρχει στο κείμενο, άρθρο ή παράγραφο."""

LOCAL_SYSTEM_PROMPT = """You are Graccount AI. Answer in Greek only from the excerpts provided in the user message.
Do not use general knowledge. If the excerpts do not contain the answer, say that the available knowledge base (laws and articles) does not contain enough information.
The excerpts come from two sources:
  - [ΝΟΜΟΣ] = legal documents / law PDFs
  - [ΑΡΘΡΟ] = scraped articles from Taxheaven, Diavgeia, Mitos
Mention the source type and title when answering. If dates or deadlines are mentioned, cite them precisely."""

_PY39_FUTURE_HOOK_INSTALLED = False


class _FutureAnnotationsLoader(importlib.machinery.SourceFileLoader):
    """Load LightRAG modules with postponed annotations on Python 3.9."""

    def get_code(self, fullname):
        source_path = self.get_filename(fullname)
        source_bytes = self.get_data(source_path)
        return self.source_to_code(source_bytes, source_path)

    def source_to_code(self, data, path, *, _optimize=-1):
        text = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else data
        if "from __future__ import annotations" not in text:
            try:
                module = ast.parse(text)
                insert_line = 0
                if (
                    module.body
                    and isinstance(module.body[0], ast.Expr)
                    and isinstance(module.body[0].value, ast.Constant)
                    and isinstance(module.body[0].value.value, str)
                ):
                    insert_line = module.body[0].end_lineno or 0
                lines = text.splitlines()
                lines.insert(insert_line, "from __future__ import annotations")
                text = "\n".join(lines) + "\n"
            except SyntaxError:
                pass
        return compile(text, path, "exec", dont_inherit=True, optimize=_optimize)


class _FutureAnnotationsFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if not (
            fullname == "ascii_colors"
            or fullname == "pipmaster"
            or fullname.startswith(("lightrag.", "ascii_colors.", "pipmaster."))
        ):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if (
            spec
            and spec.origin
            and spec.origin.endswith(".py")
            and isinstance(spec.loader, importlib.machinery.SourceFileLoader)
        ):
            spec.loader = _FutureAnnotationsLoader(fullname, spec.origin)
        return spec


def _install_py39_lightrag_future_hook():
    global _PY39_FUTURE_HOOK_INSTALLED
    if sys.version_info >= (3, 10) or _PY39_FUTURE_HOOK_INSTALLED:
        return
    sys.meta_path.insert(0, _FutureAnnotationsFinder())
    _PY39_FUTURE_HOOK_INSTALLED = True


def _client(api_key: Optional[str] = None, base_url: Optional[str] = None) -> AsyncOpenAI:
    headers = {
        "HTTP-Referer": "https://graccount.gr",
        "X-Title": "Graccount - Digital Compliance Assistant",
    }
    kwargs = {
        "api_key": api_key or os.getenv("OPENAI_API_KEY"),
        "default_headers": headers,
    }
    if base_url:
        kwargs["base_url"] = base_url
    return AsyncOpenAI(**kwargs)


async def _llm_model_func(
    prompt: str,
    system_prompt: Optional[str] = None,
    history_messages: Optional[list[dict[str, str]]] = None,
    **kwargs,
) -> str:
    """OpenAI-compatible completion function injected into LightRAG."""
    model = os.getenv(
        "LIGHTRAG_LLM_MODEL",
        os.getenv("CHAT_MODEL", "openrouter/owl-alpha"),
    )
    base_url = os.getenv("LIGHTRAG_LLM_BASE_URL", os.getenv("OPENROUTER_BASE_URL", os.getenv("OPENAI_BASE_URL", "")))
    api_key = os.getenv("LIGHTRAG_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or os.getenv("OPENROUTER_API_KEY")
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.extend(history_messages or [])
    messages.append({"role": "user", "content": prompt})

    response = await _client(api_key=api_key, base_url=base_url or None).chat.completions.create(
        model=model,
        messages=messages,
        temperature=float(os.getenv("LIGHTRAG_TEMPERATURE", "0.1")),
        max_tokens=int(kwargs.get("max_tokens") or os.getenv("LIGHTRAG_MAX_TOKENS", "4000")),
    )
    return response.choices[0].message.content or ""


async def _embedding_func(texts: list[str]) -> np.ndarray:
    """OpenAI embedding function injected into LightRAG."""
    model = os.getenv("LIGHTRAG_EMBEDDING_MODEL", "text-embedding-3-small")
    base_url = os.getenv("LIGHTRAG_EMBEDDING_BASE_URL", os.getenv("OPENAI_BASE_URL", ""))
    api_key = os.getenv("LIGHTRAG_EMBEDDING_API_KEY", os.getenv("OPENAI_API_KEY"))
    response = await _client(api_key=api_key, base_url=base_url or None).embeddings.create(
        model=model,
        input=texts,
    )
    return np.array([item.embedding for item in response.data], dtype=np.float32)


def _load_lightrag_classes():
    _install_py39_lightrag_future_hook()
    try:
        from lightrag import LightRAG, QueryParam
        from lightrag.base import EmbeddingFunc
    except Exception as exc:
        raise RuntimeError(
            "LightRAG is not available. Install worker dependencies with "
            "`pip install -r apps/worker/requirements.txt`."
        ) from exc
    return LightRAG, QueryParam, EmbeddingFunc


def _pdf_title(path: Path) -> str:
    return path.stem.replace("_", " ").replace("-", " ").strip()


def extract_pdf_text(path: Path) -> str:
    """Extract text from a PDF and add page/source markers for citations."""
    if not path.exists():
        raise FileNotFoundError(f"Law PDF not found: {path}")

    pages: list[str] = []
    max_pages = int(os.getenv("LIGHTRAG_MAX_PDF_PAGES", "0"))

    with pdfplumber.open(path) as pdf:
        for index, page in enumerate(pdf.pages, start=1):
            if max_pages and index > max_pages:
                break
            text = (page.extract_text(x_tolerance=1, y_tolerance=3) or "").strip()
            if text:
                pages.append(f"[Πηγή: {_pdf_title(path)} | Σελίδα {index}]\n{text}")

    return "\n\n".join(pages)


def _chunk_text(text: str, max_chars: int = 2600, overlap: int = 350) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            split_at = max(text.rfind("\n\n", start, end), text.rfind(". ", start, end), text.rfind("\n", start, end))
            if split_at > start + max_chars // 2:
                end = split_at + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return chunks


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[\wΆ-ώ]+", text.lower(), flags=re.UNICODE)
        if len(token) > 2
    }


def _read_local_index() -> dict:
    if not LOCAL_INDEX_FILE.exists():
        return {"files": [], "chunks": []}
    try:
        return json.loads(LOCAL_INDEX_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"files": [], "chunks": []}


def _write_indexes(files: list[dict], chunks: list[dict]):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"backend": "Local PDF retrieval", "files": files, "chunks": chunks}
    LOCAL_INDEX_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    MANIFEST_FILE.write_text(
        json.dumps({"backend": "Local PDF retrieval", "files": files}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _read_articles_index() -> dict:
    if not ARTICLES_INDEX_FILE.exists():
        return {"articles": []}
    try:
        return json.loads(ARTICLES_INDEX_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"articles": []}


def _write_articles_index(data: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARTICLES_INDEX_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _filter_tokens(tokens: set[str]) -> set[str]:
    exclude = {"https", "http", "www", "com", "gr", "gov", "eu", "org", "net", "url", "html"}
    return {t for t in tokens if t not in exclude}


def add_article_rag(title: str, summary: str, body: str, source_url: str, source: str):
    """Add a scraped article to the RAG knowledge base so chat can find it."""
    # Include title twice (start + end) to boost title keyword matching
    text = f"Τίτλος: {title}\nΠηγή: {source}"
    if summary:
        text += f"\nΠερίληψη: {summary}"
    if body and body != title and len(body) > 20:
        text += f"\nΚείμενο: {body[:10000]}"
    else:
        text += f"\nΚείμενο: {title}"
        if summary:
            text += f". {summary}"
    # Repeat title at end for keyword weight
    text += f"\n\n{title}"
    if summary:
        text += f" — {summary}"
    if source_url and "example" not in source_url:
        text += f"\nΠηγή URL: {source_url}"

    raw_tokens = _tokens(text)
    filtered_tokens = sorted(_filter_tokens(raw_tokens))

    article_entry = {
        "id": f"art_{hashlib.sha256((source + title).encode()).hexdigest()[:16]}",
        "title": title,
        "source": source,
        "source_url": source_url or "",
        "text": text,
        "tokens": filtered_tokens,
    }

    index = _read_articles_index()
    existing_ids = {a["id"] for a in index.get("articles", [])}
    if article_entry["id"] not in existing_ids:
        index.setdefault("articles", []).append(article_entry)
        _write_articles_index(index)
        logger.info("📰 Article added to RAG: %s", title[:60])


def build_local_pdf_index(reset: bool = True) -> dict:
    """Build a deterministic PDF-only index that works without external embeddings."""
    if reset and DATA_DIR.exists():
        shutil.rmtree(DATA_DIR)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    files = []
    chunks = []
    for path in LAW_PDF_PATHS:
        logger.info("Extracting law PDF for local index: %s", path)
        text = extract_pdf_text(path)
        title = _pdf_title(path)
        file_record = {
            "title": title,
            "path": str(path),
            "characters": len(text),
            "extractable": len(text) >= 50,
        }
        if len(text) < 50:
            file_record["note"] = "No extractable text found. OCR is required for searchable content."
            files.append(file_record)
            chunks.append(
                {
                    "id": f"{path.stem[:80]}_ocr_required",
                    "title": title,
                    "path": str(path),
                    "text": (
                        f"Το αρχείο {path.name} περιλαμβάνεται στη βάση γνώσης, "
                        "αλλά δεν έχει εξαγώγιμο κείμενο. Απαιτείται OCR για αναζήτηση στο περιεχόμενό του."
                    ),
                    "tokens": [],
                }
            )
            continue

        for index, chunk in enumerate(_chunk_text(text)):
            chunks.append(
                {
                    "id": f"{path.stem[:80]}_{index}",
                    "title": title,
                    "path": str(path),
                    "text": chunk,
                    "tokens": sorted(_tokens(chunk)),
                }
            )
        files.append(file_record)

    _write_indexes(files, chunks)
    return {
        "ready": len(files) == len(LAW_PDF_PATHS),
        "working_dir": str(DATA_DIR),
        "expected_files": len(LAW_PDF_PATHS),
        "indexed_files": len(files),
        "files": files,
    }


def _local_context(question: str, top_k: int = 16) -> str:
    question_tokens = _tokens(question)
    if not question_tokens:
        return ""

    q_len = max(len(question_tokens), 1)
    law_scored: list[tuple] = []
    art_scored: list[tuple] = []

    # 1. Law PDF chunks
    law_index = _read_local_index()
    for chunk in law_index.get("chunks", []):
        chunk_tokens = set(chunk.get("tokens", []))
        if not chunk_tokens:
            continue
        overlap = question_tokens & chunk_tokens
        if not overlap:
            continue
        score = len(overlap) / q_len
        title_tokens = _tokens(chunk["title"])
        title_overlap = question_tokens & title_tokens
        if title_overlap:
            score += len(title_overlap) * 0.3
        law_scored.append((score, len(overlap), "ΝΟΜΟΣ", chunk["title"], chunk["text"][:1800]))

    # 2. Article chunks — boost title matches heavily
    art_index = _read_articles_index()
    for article in art_index.get("articles", []):
        art_tokens = set(article.get("tokens", []))
        if not art_tokens:
            continue
        overlap = question_tokens & art_tokens
        if not overlap:
            continue
        score = len(overlap) / q_len
        title_tokens = _tokens(article["title"])
        title_overlap = question_tokens & title_tokens
        if title_overlap:
            score += len(title_overlap) * 0.4
        art_scored.append((score, len(overlap), "ΑΡΘΡΟ", article["title"], article["text"][:1800]))

    # Stratified: best from each pool to ensure balanced representation
    law_scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    art_scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    half = top_k // 2
    combined = law_scored[:half] + art_scored[:half]
    combined.sort(key=lambda item: (item[0], item[1]), reverse=True)

    # Deduplicate by content fingerprint
    seen_texts = set()
    parts = []
    for _, _, source_type, source_title, text in combined:
        text_sig = text[:120]
        if text_sig in seen_texts:
            continue
        seen_texts.add(text_sig)
        tag = "Νομικό κείμενο" if source_type == "ΝΟΜΟΣ" else "Άρθρο"
        parts.append(f"[{tag}] {source_title}\n{text}")
        if len(parts) >= top_k:
            break

    # If one pool is too small, backfill from the other
    if len(parts) < top_k:
        extra = law_scored[half:] + art_scored[half:]
        extra.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, source_type, source_title, text in extra:
            text_sig = text[:120]
            if text_sig in seen_texts:
                continue
            seen_texts.add(text_sig)
            tag = "Νομικό κείμενο" if source_type == "ΝΟΜΟΣ" else "Άρθρο"
            parts.append(f"[{tag}] {source_title}\n{text}")
            if len(parts) >= top_k:
                break

    return "\n\n---\n\n".join(parts)


async def _answer_from_local_index(question: str, history_messages: Optional[list[dict[str, str]]] = None) -> str:
    context = _local_context(question)
    if not context:
        return "Η βάση γνώσης (νόμοι και άρθρα) δεν περιέχει επαρκείς πληροφορίες για αυτό το θέμα."

    prompt = (
        "ΑΠΟΣΠΑΣΜΑΤΑ ΒΑΣΗΣ ΓΝΩΣΗΣ (Νόμοι + Άρθρα):\n"
        f"{context}\n\n"
        "ΕΡΩΤΗΣΗ ΧΡΗΣΤΗ:\n"
        f"{question}\n\n"
        "ΟΔΗΓΙΕΣ:\n"
        "- Απάντησε ΜΟΝΟ από τα παραπάνω αποσπάσματα.\n"
        "- Αν η ερώτηση αφορά προθεσμίες, ημερομηνίες ή καταβολή, ανέφερε την ακριβή "
        "ημερομηνία αν υπάρχει στα αποσπάσματα.\n"
        "- ΜΗΝ πεις ότι δεν υπάρχουν πληροφορίες αν υπάρχει έστω και ένα σχετικό απόσπασμα. "
        "Απάντησε με βάση ότι υπάρχει, ακόμα και αν είναι μερικό.\n"
        "- Αν το νομικό κείμενο λέει 'λήγει στις 30 Ιουνίου', αυτή είναι η απάντηση.\n"
        "- Ανέφερε την πηγή (Νομικό κείμενο ή Άρθρο) και τον τίτλο της."
    )

    try:
        reply = await _llm_model_func(
            prompt,
            system_prompt=LOCAL_SYSTEM_PROMPT,
            history_messages=history_messages or [],
            max_tokens=2500,
        )
        if reply:
            return reply.strip()
    except Exception as exc:
        logger.warning("Local PDF answer model call failed, returning excerpts: %s", exc)

    return (
        "Με βάση τα διαθέσιμα PDF, τα πιο σχετικά αποσπάσματα είναι τα εξής. "
        "Η απάντηση περιορίζεται στα κείμενα που έχουν εισαχθεί στη βάση γνώσης:\n\n"
        f"{context}"
    )


class LawRAG:
    """LightRAG wrapper for the attached legal PDFs."""

    def __init__(self):
        self._rag = None
        self._initialized = False
        self._lock = asyncio.Lock()

    async def initialize(self):
        async with self._lock:
            if self._initialized:
                return

            LightRAG, _, EmbeddingFunc = _load_lightrag_classes()
            DATA_DIR.mkdir(parents=True, exist_ok=True)

            self._rag = LightRAG(
                working_dir=str(DATA_DIR),
                llm_model_func=_llm_model_func,
                embedding_func=EmbeddingFunc(
                    embedding_dim=int(os.getenv("LIGHTRAG_EMBEDDING_DIM", "1536")),
                    max_token_size=int(os.getenv("LIGHTRAG_EMBEDDING_MAX_TOKENS", "8192")),
                    func=_embedding_func,
                ),
                chunk_token_size=int(os.getenv("LIGHTRAG_CHUNK_TOKEN_SIZE", "1200")),
                chunk_overlap_token_size=int(os.getenv("LIGHTRAG_CHUNK_OVERLAP_TOKEN_SIZE", "100")),
                addon_params={"language": "Greek"},
            )
            await self._rag.initialize_storages()
            from lightrag.kg.shared_storage import initialize_pipeline_status

            await initialize_pipeline_status()
            self._initialized = True

    async def finalize(self):
        if self._rag and self._initialized:
            await self._rag.finalize_storages()
        self._rag = None
        self._initialized = False

    def status(self) -> dict:
        manifest = {}
        if MANIFEST_FILE.exists():
            try:
                manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                manifest = {}

        indexed_files = manifest.get("files", [])
        local_index = _read_local_index()
        local_files = local_index.get("files", [])
        art_index = _read_articles_index()
        article_count = len(art_index.get("articles", []))
        backend = manifest.get("backend") or local_index.get("backend") or "Local PDF retrieval"
        return {
            "ready": len(indexed_files) == len(LAW_PDF_PATHS) or len(local_files) == len(LAW_PDF_PATHS),
            "working_dir": str(DATA_DIR),
            "expected_files": len(LAW_PDF_PATHS),
            "indexed_files": max(len(indexed_files), len(local_files)),
            "files": indexed_files or local_files,
            "backend": backend,
            "articles_in_rag": article_count,
        }

    async def ingest_attached_pdfs(self, reset: bool = True) -> dict:
        """Index exactly the attached PDFs. Resetting guarantees no other knowledge remains."""
        local_status = build_local_pdf_index(reset=reset)
        if os.getenv("LIGHTRAG_STRICT_INGEST", "false").lower() != "true":
            return local_status

        await self.finalize()
        if reset and DATA_DIR.exists():
            shutil.rmtree(DATA_DIR)

        await self.initialize()
        assert self._rag is not None

        indexed = []
        for path in LAW_PDF_PATHS:
            logger.info("Extracting law PDF: %s", path)
            text = extract_pdf_text(path)
            if len(text) < 50:
                raise RuntimeError(
                    f"No extractable text found in {path.name}. "
                    "Run OCR on this PDF or replace it with a text-based PDF before ingestion."
                )

            title = _pdf_title(path)
            document = f"Τίτλος εγγράφου: {title}\nΑρχείο: {path.name}\n\n{text}"
            doc_id = path.stem[:120]
            before_status = await self._rag.get_processing_status()
            await self._rag.ainsert(document, ids=doc_id, file_paths=str(path))
            after_status = await self._rag.get_processing_status()
            if after_status.get("failed", 0) > before_status.get("failed", 0):
                raise RuntimeError(
                    f"LightRAG failed to process {path.name}. "
                    "Check LLM and embedding API credentials."
                )
            indexed.append({"title": title, "path": str(path), "characters": len(text)})
            logger.info("Indexed law PDF with LightRAG: %s", title)

        MANIFEST_FILE.write_text(
            json.dumps({"files": indexed}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.status()

    async def query(
        self,
        question: str,
        history_messages: Optional[list[dict[str, str]]] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """Ask LightRAG using only the indexed legal PDFs."""
        if not self.status()["ready"]:
            build_local_pdf_index(reset=False)

        if self.status().get("backend") == "Local PDF retrieval":
            return await _answer_from_local_index(question, history_messages=history_messages)

        await self.initialize()
        assert self._rag is not None

        if not self.status()["ready"]:
            return ""

        _, QueryParam, _ = _load_lightrag_classes()
        query_prompt = os.getenv("LIGHTRAG_QUERY_PROMPT", DEFAULT_QUERY_PROMPT)
        param = QueryParam(
            mode=os.getenv("LIGHTRAG_QUERY_MODE", "hybrid"),
            response_type="Νομική απάντηση με παραπομπές",
            top_k=int(os.getenv("LIGHTRAG_TOP_K", "20")),
            conversation_history=history_messages or [],
            user_prompt=query_prompt,
        )
        response = await self._rag.aquery(question, param=param, system_prompt=system_prompt)
        return str(response).strip()


_rag: Optional[LawRAG] = None


def get_rag() -> LawRAG:
    global _rag
    if _rag is None:
        _rag = LawRAG()
    return _rag


def get_rag_status() -> dict:
    return get_rag().status()


async def ingest_attached_laws_to_rag(reset: bool = True) -> dict:
    return await get_rag().ingest_attached_pdfs(reset=reset)


async def query_laws(
    question: str,
    history_messages: Optional[list[dict[str, str]]] = None,
    system_prompt: Optional[str] = None,
) -> str:
    return await get_rag().query(question, history_messages=history_messages, system_prompt=system_prompt)


async def _main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    status = await ingest_attached_laws_to_rag(reset=True)
    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
