"""Opt-in PostgreSQL checks for hybrid retrieval (Spec 06, Requirements 1.x schema, 5.1, 5.8).

Skipped unless CIVICSTEIN_LIVE_DB=1, and skipped when the configured database is
below migration 0007. Connection details are never printed.

- The synthetic-document check runs inside one outer transaction that is always
  rolled back; the synthetic rows also carry a unique id-based tag, so nothing
  persists and nothing else is touched.
- The real-content check is read-only and is skipped when no chunks are ingested.
  It prints the top results compactly (ids, Source ids, pages, scores; no text).
"""

from __future__ import annotations

import hashlib
import os
import uuid

import pytest

LIVE = os.environ.get("CIVICSTEIN_LIVE_DB") == "1"
SYNTHETIC = "SYNTHETIC LIVE TEST"
DIMS = 384


def _configured_url() -> str | None:
    """Resolve DATABASE_URL before the suite's isolated environment replaces it."""
    if not LIVE:
        return None
    try:
        from app.core.config import Settings

        return Settings().database_url
    except Exception:  # noqa: BLE001  (never surface configuration values)
        return None


LIVE_URL = _configured_url()

pytestmark = pytest.mark.skipif(not LIVE, reason="Live database checks run only with CIVICSTEIN_LIVE_DB=1.")


def _engine():
    if not LIVE_URL:
        pytest.fail("CIVICSTEIN_LIVE_DB=1 but DATABASE_URL could not be loaded from Settings.")
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    return create_async_engine(LIVE_URL, poolclass=NullPool, hide_parameters=True,
                               connect_args={"timeout": 10, "command_timeout": 60, "statement_cache_size": 0})


async def _require_0007(session) -> None:
    from sqlalchemy import text

    version = await session.scalar(text("SELECT version_num FROM alembic_version"))
    if version is None or version < "0007":
        pytest.skip("Migration 0007 has not been applied to the configured database.")


def _settings():
    from types import SimpleNamespace

    return SimpleNamespace(
        KNOWLEDGE_VECTOR_K=12, KNOWLEDGE_KEYWORD_K=12, KNOWLEDGE_RRF_K=60, KNOWLEDGE_RESULT_LIMIT=6,
        KNOWLEDGE_MIN_VECTOR_SIMILARITY=0.35, KNOWLEDGE_MIN_KEYWORD_TERMS=2, KNOWLEDGE_DOMAIN_BOOST=1.2,
    )


async def test_live_schema_and_synthetic_document_in_rolled_back_transaction():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.intelligence.embeddings import FakeEmbedder
    from app.knowledge.retrieval import _vector_literal, _vector_schema, hybrid_search, normalize_text

    engine = _engine()
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
                await _require_0007(session)

                vtype = await session.scalar(text(
                    "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                    "WHERE attrelid = 'knowledge_chunks'::regclass AND attname = 'embedding'"))
                assert vtype and vtype.endswith("vector(384)")
                generated = await session.scalar(text(
                    "SELECT attgenerated::text FROM pg_attribute WHERE attrelid = 'knowledge_chunks'::regclass "
                    "AND attname = 'search_tsv' AND NOT attisdropped"))
                assert generated == "s"
                index_def = await session.scalar(text(
                    "SELECT indexdef FROM pg_indexes WHERE tablename = 'knowledge_chunks' "
                    "AND indexname = 'ix_knowledge_chunks_search_tsv'"))
                assert index_def and "gin" in index_def.lower()

                tag = uuid.uuid4().hex[:12]
                doc_id = uuid.uuid4()
                source_id = f"synthetic-live-{tag}"
                await session.execute(text(
                    "INSERT INTO knowledge_documents (id, source_id, title, publisher, url, domain, status, "
                    "redistributable, chunk_count, created_at, updated_at) VALUES (:id, :sid, :title, 'Synthetic', "
                    "NULL, 'water_supply', 'ingested', false, 1, now(), now())"),
                    {"id": doc_id, "sid": source_id, "title": f"{SYNTHETIC} {tag}"})
                # Rare invented tokens keep the synthetic chunk distinguishable from real manuals.
                body = (f"{SYNTHETIC} zqxleak{tag} quorvalve{tag}: a synthetic water main leak under the "
                        "carriageway softens the subgrade near the pipe joint.")
                embedder = FakeEmbedder()
                # The live corpus holds thousands of real chunks that match "water main leak" better than
                # this synthetic body, so ranking assertions use only the invented tokens, and the stored
                # vector is the normalized form of exactly that query (as hybrid_search embeds it).
                unique_query = f"zqxleak{tag} quorvalve{tag}"
                vec = embedder.embed([normalize_text(unique_query)])[0]
                schema = await _vector_schema(session)
                chunk_id = f"kc_live_{tag}"
                await session.execute(text(
                    "INSERT INTO knowledge_chunks (id, document_id, chunk_id, ordinal, section_path, page_start, "
                    "page_end, domain, text, text_sha256, token_count, embedding, embedding_model, embedding_dims, "
                    "chunker_version, created_at) VALUES (:id, :doc, :cid, 0, '1 Synthetic', 3, 4, 'water_supply', "
                    f":body, :sha, 30, CAST(CAST(:vec AS text) AS {schema}.vector({DIMS})), :model, {DIMS}, 'c1', "
                    "now())"),
                    {"id": uuid.uuid4(), "doc": doc_id, "cid": chunk_id, "body": body,
                     "sha": hashlib.sha256(body.encode()).hexdigest(), "vec": _vector_literal(vec),
                     "model": embedder.model_name})

                # Generated tsvector is populated and matches the invented tokens.
                assert await session.scalar(text(
                    "SELECT search_tsv @@ websearch_to_tsquery('english', :q) FROM knowledge_chunks "
                    "WHERE chunk_id = :cid"), {"q": f"zqxleak{tag}", "cid": chunk_id}) is True

                # FakeEmbedder vectors only compare with chunks of the same model name, i.e. this one.
                result = await hybrid_search(session, unique_query, domains=["water_supply"], settings=_settings(),
                                             embedder=embedder)
                assert result.status == "ok" and result.degraded == []
                top = result.hits[0]
                assert top.chunk_id == chunk_id and top.source_id == source_id
                assert top.vector_rank == 1 and top.keyword_rank == 1 and top.untrusted is True
                assert (top.page_start, top.page_end) == (3, 4) and top.section_path == "1 Synthetic"

                keyword_only = await hybrid_search(session, f"zqxleak{tag} quorvalve{tag}",
                                                   settings=_settings(), embedder=_Broken())
                assert keyword_only.degraded == ["vector_unavailable"]
                assert keyword_only.hits and keyword_only.hits[0].chunk_id == chunk_id
                await session.close()
            finally:
                await outer.rollback()  # always: nothing from this test persists
    finally:
        await engine.dispose()


class _Broken:
    model_name = "unavailable"
    dims = DIMS

    def embed(self, texts):
        from app.intelligence.embeddings import EmbeddingUnavailable

        raise EmbeddingUnavailable("model_load_failed")


async def test_live_read_only_query_over_ingested_content():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.knowledge.retrieval import hybrid_search

    engine = _engine()
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                session = AsyncSession(bind=conn, expire_on_commit=False)
                await _require_0007(session)
                model = await session.scalar(text("SELECT embedding_model FROM knowledge_chunks LIMIT 1"))
                if model is None:
                    pytest.skip("No knowledge chunks are ingested yet.")
                from app.core.config import get_settings
                from app.intelligence.embeddings import FastEmbedEmbedder

                # The suite's isolated settings may select the fake backend; use the ingested model.
                embedder = FastEmbedEmbedder(model, get_settings().EMBEDDING_CACHE_DIR)
                result = await hybrid_search(session, "water main leak repair", domains=["water_supply"],
                                             settings=_settings(), embedder=embedder)
                print(f"\nstatus={result.status} degraded={result.degraded} version={result.knowledge_version}")
                for h in result.hits:
                    print(f"  {h.fused_score:.4f} v={h.vector_rank}/{h.vector_similarity and round(h.vector_similarity, 3)}"
                          f" k={h.keyword_rank} {h.source_id} p{h.page_start}-{h.page_end} {h.chunk_id}")
                assert result.status == "ok" and result.hits
                assert all(h.source_id and h.chunk_id and h.untrusted for h in result.hits)
                assert any(h.page_start is not None for h in result.hits)
                await session.close()
            finally:
                await outer.rollback()  # read-only; rollback for symmetry
    finally:
        await engine.dispose()
