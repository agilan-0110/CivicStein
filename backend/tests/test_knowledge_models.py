"""Knowledge documents and chunks: migration 0007 and ORM constraints (Spec 06, Requirement 4.1)."""

from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument

BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "migrations" / "versions" / "0007_knowledge.py"


def _load_migration():
    spec = importlib.util.spec_from_file_location("migration_0007", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _chunk(document: KnowledgeDocument, ordinal: int, **overrides) -> KnowledgeChunk:
    values = dict(
        document_id=document.id, chunk_id=f"kc_{ordinal:032d}", ordinal=ordinal, section_path="1 > 1.1",
        page_start=1, page_end=2, domain=document.domain, text="Leakage softens the subgrade.",
        text_sha256="0" * 64, token_count=6, embedding=[0.0] * 384,
        embedding_model="sentence-transformers/all-MiniLM-L6-v2", embedding_dims=384, chunker_version="c1",
    )
    values.update(overrides)
    return KnowledgeChunk(**values)


async def _document(session, source_id: str = "src-a") -> KnowledgeDocument:
    doc = KnowledgeDocument(source_id=source_id, title="Manual", domain="water_supply")
    session.add(doc)
    await session.flush()
    return doc


def test_migration_0007_chain_and_postgres_ddl():
    module = _load_migration()
    assert (module.revision, module.down_revision) == ("0007", "0006")
    assert module.EMBEDDING_DIMS == 384 and module.MAX_CHUNK_TOKENS == 254
    source = MIGRATION.read_text(encoding="utf-8")
    assert "vector({EMBEDDING_DIMS})" in source and "pg_extension" in source
    assert "GENERATED ALWAYS AS" in source and "to_tsvector('english'::regconfig" in source
    assert "USING gin (search_tsv)" in source
    assert "DROP EXTENSION" not in source
    down = source[source.index("def downgrade()"):]
    assert 'op.drop_table("knowledge_chunks")' in down and 'op.drop_table("knowledge_documents")' in down
    assert down.count("drop_table") == 2


def test_migration_0007_offline_sql(monkeypatch):
    """Render the full chain offline and check the PostgreSQL DDL for 0007."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/offline")
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", "")
    output = StringIO()
    config = Config(str(BACKEND / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    get_settings.cache_clear()
    try:
        command.upgrade(config, "0006:0007", sql=True)
    finally:
        get_settings.cache_clear()
    sql = output.getvalue()
    assert "CREATE TABLE knowledge_documents" in sql and "CREATE TABLE knowledge_chunks" in sql
    assert "TYPE extensions.vector(384)" in sql
    assert "search_tsv tsvector GENERATED ALWAYS AS" in sql and "STORED" in sql
    assert "CREATE INDEX ix_knowledge_chunks_search_tsv ON knowledge_chunks USING gin (search_tsv)" in sql
    assert "UNIQUE (chunk_id)" in sql.replace("CONSTRAINT uq_knowledge_chunks_chunk_id ", "")
    assert "token_count BETWEEN 1 AND 254" in sql and "embedding_dims = 384" in sql
    assert "VALUES ('0007')" in sql or "version_num='0007'" in sql


def test_models_registered_and_match_migration_names():
    from app.core.database import Base
    import app.modules.registry  # noqa: F401

    assert {"knowledge_documents", "knowledge_chunks"} <= set(Base.metadata.tables)
    chunks = KnowledgeChunk.__table__
    names = {c.name for c in chunks.constraints if c.name}
    assert {
        "uq_knowledge_chunks_chunk_id", "uq_knowledge_chunks_document_ordinal", "ck_knowledge_chunks_page_range",
        "ck_knowledge_chunks_token_count", "ck_knowledge_chunks_dims",
    } <= names
    assert "search_tsv" not in chunks.c  # PostgreSQL-only generated column
    docs = {c.name for c in KnowledgeDocument.__table__.constraints if c.name}
    assert {"uq_knowledge_documents_source_id", "ck_knowledge_documents_status"} <= docs


async def test_unique_source_and_chunk_ids(auth_db):
    async with auth_db() as session:
        await _document(session, "src-a")
        session.add(KnowledgeDocument(source_id="src-a", title="Copy", domain="roads"))
        with pytest.raises(IntegrityError):
            await session.flush()
    async with auth_db() as session:
        a = await _document(session, "src-b")
        b = await _document(session, "src-c")
        session.add_all([_chunk(a, 0), _chunk(b, 0, chunk_id="kc_" + "0" * 32)])
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.parametrize("overrides", [
    {"token_count": 0}, {"token_count": 255}, {"embedding_dims": 383}, {"page_start": 3, "page_end": 2},
])
async def test_chunk_checks_reject_invalid_rows(auth_db, overrides):
    async with auth_db() as session:
        doc = await _document(session)
        session.add(_chunk(doc, 0, **overrides))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_valid_chunks_and_document_defaults(auth_db):
    async with auth_db() as session:
        doc = await _document(session)
        session.add_all([_chunk(doc, 0, token_count=254), _chunk(doc, 1, chunk_id="kc_x", page_start=None)])
        await session.flush()
        assert doc.status == "pending" and doc.redistributable is False and doc.chunk_count == 0
        stored = (await session.execute(sa.select(sa.func.count()).select_from(KnowledgeChunk))).scalar_one()
        assert stored == 2
    fk = next(iter(KnowledgeChunk.__table__.c.document_id.foreign_keys))
    assert fk.ondelete == "CASCADE"
    assert 'ForeignKey("knowledge_documents.id", ondelete="CASCADE")' in MIGRATION.read_text(encoding="utf-8")


async def test_document_status_check(auth_db):
    async with auth_db() as session:
        session.add(KnowledgeDocument(source_id="src-z", title="T", domain="roads", status="done"))
        with pytest.raises(IntegrityError):
            await session.flush()
