"""Chat router - Ask AI backed only by the LightRAG law database."""

import os
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv(override=True)

logger = logging.getLogger("graccount.chat")

router = APIRouter()

from app.services.law_rag import get_rag_status, ingest_attached_laws_to_rag, query_laws

CHAT_SYSTEM_PROMPT = """You are Graccount AI. Answer only through the configured LightRAG legal knowledge base.
Do not answer from general model knowledge. The final production system prompt will be provided separately."""


class ChatMessage(BaseModel):
    role: str = Field(..., description="user or assistant")
    content: str = Field(..., description="Message text")


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., description="Full conversation history")
    query: str = Field(..., description="New user question")


class ChatResponse(BaseModel):
    reply: str
    disclaimer: str = "AI-generated response based only on the configured legal PDFs. Always verify with official sources."
    used_law_database: bool = False


class RagStatusResponse(BaseModel):
    ready: bool
    working_dir: str
    expected_files: int
    indexed_files: int
    files: list[dict] = []
    backend: str = "unknown"


@router.post("/message", response_model=ChatResponse)
async def chat_message(request: ChatRequest):
    """Send a chat message and get a LightRAG-only legal answer."""
    if not request.query or len(request.query.strip()) < 1:
        raise HTTPException(status_code=400, detail="Query too short")

    logger.info(f"💬 Chat query: {request.query[:80]}")

    try:
        history = [{"role": msg.role, "content": msg.content} for msg in request.messages]
        reply = await query_laws(
            request.query,
            history_messages=history,
            system_prompt=CHAT_SYSTEM_PROMPT,
        )

        if not reply:
            reply = "Η βάση νομικών κειμένων δεν περιέχει επαρκείς πληροφορίες για αυτό το θέμα."

        return ChatResponse(
            reply=reply.strip(),
            disclaimer="AI-generated response based only on the configured legal PDFs. Always verify with official sources.",
            used_law_database=True,
        )

    except Exception as e:
        logger.error(f"Chat failed: {e}")
        raise HTTPException(status_code=500, detail=f"Chat processing failed: {str(e)}")


@router.get("/rag/status", response_model=RagStatusResponse)
async def rag_status():
    """Return LightRAG indexing status for the attached law PDFs."""
    return get_rag_status()


@router.post("/rag/ingest", response_model=RagStatusResponse)
async def rag_ingest(reset: bool = True):
    """Rebuild LightRAG from exactly the attached law PDFs."""
    try:
        return await ingest_attached_laws_to_rag(reset=reset)
    except Exception as e:
        logger.error(f"LightRAG ingestion failed: {e}")
        raise HTTPException(status_code=500, detail=f"LightRAG ingestion failed: {str(e)}")
