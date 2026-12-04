"""Ingested engineering documents and their chunks (Spec 06, migration 0007).

PostgreSQL stores `KnowledgeChunk.embedding` as pgvector `vector(384)` and has
a generated, GIN-indexed `search_tsv` column (migration 0007). The ORM maps
`embedding` as JSON and omits `search_tsv`: ingestion and retrieval read and
write both through explicit SQL casts on PostgreSQL, and the JSON type is used
only by SQLite in isolated tests (as with `ComplaintEmbedding`).

Metadata (title, publisher, URL, licensing) is copied only from
`knowledge/sources.json`; `sha256` always describes the stored chunks.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow

EMBEDDING_DIMS = 384
MAX_CHUNK_TOKENS = 254  # MiniLM 256-token limit minus [CLS] and [SEP]
DOCUMENT_STATUSES = ("pending", "ingested", "failed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("source_id", name="uq_knowledge_documents_source_id"),
        CheckConstraint(_in("status", DOCUMENT_STATUSES), name="ck_knowledge_documents_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_id: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    publisher: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    licensing: Mapped[str | None] = mapped_column(Text, nullable=True)
    redistributable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    error_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pages_ingested: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ingestion_version: Mapped[str | None] = mapped_column(String(48), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("chunk_id", name="uq_knowledge_chunks_chunk_id"),
        UniqueConstraint("document_id", "ordinal", name="uq_knowledge_chunks_document_ordinal"),
        CheckConstraint(
            "page_start IS NULL OR page_end IS NULL OR page_start <= page_end",
            name="ck_knowledge_chunks_page_range",
        ),
        CheckConstraint(
            f"token_count BETWEEN 1 AND {MAX_CHUNK_TOKENS}", name="ck_knowledge_chunks_token_count"
        ),
        CheckConstraint(f"embedding_dims = {EMBEDDING_DIMS}", name="ck_knowledge_chunks_dims"),
        Index("ix_knowledge_chunks_domain", "domain"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False
    )
    chunk_id: Mapped[str] = mapped_column(String(40), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True)  # " > " joined
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(120), nullable=False)
    embedding_dims: Mapped[int] = mapped_column(Integer, nullable=False, default=EMBEDDING_DIMS)
    chunker_version: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
