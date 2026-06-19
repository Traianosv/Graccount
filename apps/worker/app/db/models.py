"""
SQLAlchemy ORM models mirroring the Prisma-defined PostgreSQL tables.

These models map 1:1 to the tables created by `prisma migrate dev`.
We only define the tables the worker needs to read/write.
"""

import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import (
    String, Text, DateTime, Boolean, Integer, Enum, Index,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# ─── Enums (must match Prisma enum values exactly) ─────────

class ArticleSource(str, enum.Enum):
    TAXHEAVEN = "TAXHEAVEN"
    DIAVGEIA = "DIAVGEIA"
    MITOS = "MITOS"
    MANUAL = "MANUAL"


class ArticlePriority(str, enum.Enum):
    URGENT = "URGENT"
    STRUCTURAL = "STRUCTURAL"
    INFORMATIONAL = "INFORMATIONAL"


class ArticleStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    ARCHIVED = "ARCHIVED"


class DeadlineEventKind(str, enum.Enum):
    OPENING = "OPENING"
    CLOSING = "CLOSING"
    IMPLEMENTATION = "IMPLEMENTATION"


# ─── Base ───────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ─── Article ────────────────────────────────────────────────

class Article(Base):
    """
    Maps to the `articles` table created by Prisma.
    Contains ingested content from Taxheaven, Diavgeia, MITOS.
    """
    __tablename__ = "articles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    external_id: Mapped[Optional[str]] = mapped_column(
        "externalId", String, unique=True, nullable=True,
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    action_required: Mapped[Optional[str]] = mapped_column(
        "actionRequired", Text, nullable=True,
    )
    affected_parties: Mapped[Optional[str]] = mapped_column(
        "affectedParties", Text, nullable=True,
    )
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(
        "sourceUrl", String, nullable=True,
    )
    source: Mapped[ArticleSource] = mapped_column(
        Enum(ArticleSource, name="ArticleSource", create_type=False),
        nullable=False,
    )
    priority: Mapped[ArticlePriority] = mapped_column(
        Enum(ArticlePriority, name="ArticlePriority", create_type=False),
        default=ArticlePriority.INFORMATIONAL,
    )
    status: Mapped[ArticleStatus] = mapped_column(
        Enum(ArticleStatus, name="ArticleStatus", create_type=False),
        default=ArticleStatus.PENDING,
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        "publishedAt", DateTime(timezone=True), nullable=True,
    )
    scraped_at: Mapped[datetime] = mapped_column(
        "scrapedAt", DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(
        "processedAt", DateTime(timezone=True), nullable=True,
    )
    pinecone_id: Mapped[Optional[str]] = mapped_column(
        "pineconeId", String, nullable=True,
    )
    embedding_model: Mapped[Optional[str]] = mapped_column(
        "embeddingModel", String, nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        "createdAt", DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        "updatedAt", DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("articles_source_publishedAt_idx", "source", "publishedAt"),
        Index("articles_priority_idx", "priority"),
        Index("articles_externalId_idx", "externalId"),
        Index("articles_status_idx", "status"),
    )

    def __repr__(self) -> str:
        return f"<Article id={self.id} title='{self.title[:40]}...' source={self.source}>"


class LawTypeEnum(str, enum.Enum):
    LAW = "LAW"
    FEK = "FEK"
    CIRCULAR = "CIRCULAR"
    MD = "MD"
    REGULATION = "REGULATION"
    CODIFICATION = "CODIFICATION"


class Law(Base):
    __tablename__ = "laws"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[LawTypeEnum] = mapped_column(Enum(LawTypeEnum, name="LawType", create_type=False), nullable=False)
    reference: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    source_url: Mapped[str] = mapped_column("sourceUrl", String, nullable=False)
    source_name: Mapped[str] = mapped_column("sourceName", String, nullable=False)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_count: Mapped[int] = mapped_column("chunkCount", Integer, default=0)
    published_at: Mapped[Optional[datetime]] = mapped_column("publishedAt", DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column("ingestedAt", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column("updatedAt", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("laws_type_idx", "type"),
        Index("laws_reference_idx", "reference"),
    )


class LawChunk(Base):
    __tablename__ = "law_chunks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column("tokenCount", Integer, default=0)
    embedding: Mapped[Optional[bytes]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column("createdAt", DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    law_id: Mapped[str] = mapped_column("lawId", String, nullable=False)

    __table_args__ = (
        Index("law_chunks_lawId_idx", "lawId"),
    )