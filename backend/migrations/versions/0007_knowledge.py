"""Knowledge documents and chunks for hybrid retrieval (Spec 06).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-05

- knowledge_documents: one row per Source in knowledge/sources.json (unique
  source_id). `sha256` describes the stored chunks, not a newer file that
  failed to ingest.
- knowledge_chunks: unique chunk_id, unique (document_id, ordinal), page range,
  token count (1..254) and dimension (384) checks, pgvector `vector(384)`
  embedding qualified with the schema the vector extension actually lives in
  (looked up as in 0005), and a STORED generated English tsvector over the
  section path (weight B) and text (weight A) with a GIN index. The
  `'english'::regconfig` form of to_tsvector is IMMUTABLE, as a generated
  column requires.

No approximate vector index: the corpus is a few thousand chunks and an exact
scan keeps evaluation reproducible.

Downgrade drops only these two tables. The vector extension stays installed
(see 0005).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIMS = 384
MAX_CHUNK_TOKENS = 254
DOCUMENT_STATUSES = ("pending", "ingested", "failed")
TSV_INDEX = "ix_knowledge_chunks_search_tsv"


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _is_postgresql() -> bool:
    return op.get_context().dialect.name == "postgresql"


def _vector_schema() -> str:
    """Quoted schema of the vector extension (created by 0005)."""
    if op.get_context().as_sql:  # offline rendering: assume the Supabase layout
        return "extensions"
    schema = op.get_bind().execute(
        sa.text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'vector'"
        )
    ).scalar()
    if schema is None:
        raise RuntimeError("Migration 0007 requires the vector extension (installed by revision 0005).")
    return _quote(schema)


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_id", sa.String(80), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("licensing", sa.Text(), nullable=True),
        sa.Column("redistributable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("error_code", sa.String(48), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("pages_ingested", sa.Integer(), nullable=True),
        sa.Column("page_limit", sa.Integer(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ingestion_version", sa.String(48), nullable=True),
        sa.Column("embedding_model", sa.String(120), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
        _now("updated_at"),
        sa.UniqueConstraint("source_id", name="uq_knowledge_documents_source_id"),
        sa.CheckConstraint(_in("status", DOCUMENT_STATUSES), name="ck_knowledge_documents_status"),
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id", sa.Uuid(), sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("chunk_id", sa.String(40), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("section_path", sa.Text(), nullable=True),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.Text(), nullable=False),  # retyped to vector below
        sa.Column("embedding_model", sa.String(120), nullable=False),
        sa.Column("embedding_dims", sa.Integer(), nullable=False),
        sa.Column("chunker_version", sa.String(16), nullable=False),
        _now("created_at"),
        sa.UniqueConstraint("chunk_id", name="uq_knowledge_chunks_chunk_id"),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_knowledge_chunks_document_ordinal"),
        sa.CheckConstraint(
            "page_start IS NULL OR page_end IS NULL OR page_start <= page_end",
            name="ck_knowledge_chunks_page_range",
        ),
        sa.CheckConstraint(f"token_count BETWEEN 1 AND {MAX_CHUNK_TOKENS}", name="ck_knowledge_chunks_token_count"),
        sa.CheckConstraint(f"embedding_dims = {EMBEDDING_DIMS}", name="ck_knowledge_chunks_dims"),
    )
    op.create_index("ix_knowledge_chunks_domain", "knowledge_chunks", ["domain"])

    if not _is_postgresql():  # pgvector and generated tsvector are PostgreSQL-only
        return
    vector = _vector_schema()
    op.execute(
        f"ALTER TABLE knowledge_chunks ALTER COLUMN embedding TYPE {vector}.vector({EMBEDDING_DIMS}) "
        f"USING embedding::{vector}.vector({EMBEDDING_DIMS})"
    )
    op.execute(
        "ALTER TABLE knowledge_chunks ADD COLUMN search_tsv tsvector GENERATED ALWAYS AS ("
        "setweight(to_tsvector('english'::regconfig, coalesce(section_path, '')), 'B') || "
        "setweight(to_tsvector('english'::regconfig, text), 'A')"
        ") STORED"
    )
    op.execute(f"CREATE INDEX {TSV_INDEX} ON knowledge_chunks USING gin (search_tsv)")


def downgrade() -> None:
    if _is_postgresql():
        op.execute(f"DROP INDEX IF EXISTS {TSV_INDEX}")
    op.drop_index("ix_knowledge_chunks_domain", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")
    op.drop_table("knowledge_documents")
    # The vector extension is intentionally left installed (see 0005).
