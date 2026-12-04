"""Ingestion persistence, failure handling and idempotence (Spec 06, Requirement 4).

SQLite in memory with the deterministic FakeEmbedder and the approximate
WhitespacePunctCounter; no network, no model download, no live database.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

pytest.importorskip("pypdf")
from pypdf import PdfWriter  # noqa: E402
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject  # noqa: E402

from app.intelligence.embeddings import EmbeddingUnavailable, FakeEmbedder  # noqa: E402
from app.knowledge import ingest as ingest_mod  # noqa: E402
from app.knowledge.chunking import chunk_document  # noqa: E402
from app.knowledge.ingest import INGESTION_VERSION, Ingester  # noqa: E402
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument  # noqa: E402
from app.knowledge.parsing import parse_document  # noqa: E402
from app.knowledge.sources import load_sources, source_file  # noqa: E402
from app.knowledge.tokenizer import WhitespacePunctCounter  # noqa: E402

WORDS = ("leak", "pipe", "joint", "subgrade", "erosion", "pothole", "drain", "valve", "repair", "inspection",
         "pavement", "settlement", "water", "main", "burst", "cavity", "luminaire", "cable", "flood", "the")
COUNTER = WhitespacePunctCounter()


def _settings(**overrides) -> SimpleNamespace:
    values = dict(
        KNOWLEDGE_MIN_CHARS_PER_PAGE=0, KNOWLEDGE_CHUNK_TARGET_TOKENS=40, KNOWLEDGE_CHUNK_OVERLAP_TOKENS=8,
        KNOWLEDGE_CHUNK_MAX_TOKENS=254, KNOWLEDGE_EMBED_BATCH=4, KNOWLEDGE_PAGE_LIMITS="",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _markdown(paragraphs: Sequence[str]) -> str:
    return "# Manual\n\n" + "\n\n".join(paragraphs) + "\n"


def _corpus(root: Path, docs: dict[str, str], *, suffix: str = ".md") -> Path:
    """Write knowledge/sources.json and documents; returns the knowledge dir."""
    kdir = root / "knowledge"
    (kdir / "documents").mkdir(parents=True, exist_ok=True)
    sources = []
    for sid, content in docs.items():
        (kdir / "documents" / f"{sid}{suffix}").write_text(content, encoding="utf-8")
        sources.append({"id": sid, "title": f"Title {sid}", "local_path": f"knowledge/documents/{sid}{suffix}",
                        "domain": "water_supply", "publisher": "Test", "github_redistributable": False})
    (kdir / "sources.json").write_text(json.dumps({"sources": sources}), encoding="utf-8")
    return kdir


def _pdf(path: Path, pages: list[list[str]]) -> None:
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for lines in pages:
        page = writer.add_blank_page(612, 792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        ops = ["BT", "/F1 10 Tf", "72 740 Td", "12 TL"] + [f"({line}) Tj T*" for line in lines] + ["ET"]
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1"))
        page.replace_contents(stream)
    with path.open("wb") as fh:
        writer.write(fh)


async def _factory():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base
    from app.modules import registry  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _run(factory, kdir: Path, *, ingester_cls=Ingester, embedder=None, force=False, dry_run=False, **settings):
    ingester = ingester_cls(factory, embedder=embedder or FakeEmbedder(), counter=COUNTER,
                            settings=_settings(**settings), base_dir=kdir)
    report = await ingester.run(load_sources(kdir), force=force, dry_run=dry_run)
    return {d.source_id: d for d in report.documents}


async def _stored(factory) -> dict[str, list[tuple]]:
    async with factory() as session:
        rows = (await session.execute(
            sa.select(KnowledgeDocument.source_id, KnowledgeChunk.id, KnowledgeChunk.chunk_id, KnowledgeChunk.text,
                      KnowledgeChunk.embedding_model, KnowledgeChunk.embedding_dims, KnowledgeChunk.chunker_version)
            .join(KnowledgeChunk, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .order_by(KnowledgeDocument.source_id, KnowledgeChunk.ordinal)
        )).all()
    out: dict[str, list[tuple]] = {}
    for sid, *rest in rows:
        out.setdefault(sid, []).append(tuple(rest))
    return out


async def _doc(factory, sid: str) -> KnowledgeDocument | None:
    async with factory() as session:
        return await session.scalar(sa.select(KnowledgeDocument).where(KnowledgeDocument.source_id == sid))


def _expected(kdir: Path, sid: str, **settings) -> list[tuple[str, str]]:
    source = next(s for s in load_sources(kdir) if s.id == sid)
    doc = parse_document(source_file(source, kdir), sid)
    return [(c.chunk_id, c.text) for c in chunk_document(doc, COUNTER, _settings(**settings))]


PARAS = [" ".join(WORDS[i:] + WORDS[:i]) + "." for i in range(6)]


class FailingEmbedder(FakeEmbedder):
    def embed(self, texts):
        if any("FAILME" in t for t in texts):
            raise EmbeddingUnavailable("inference_failed")
        return super().embed(texts)


# --------------------------------------------------------------------------- examples


async def test_ingest_stores_chunks_with_model_metadata_then_skips(tmp_path: Path):
    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS), "src-b": _markdown(PARAS[:2])})
    engine, factory = await _factory()
    try:
        first = await _run(factory, kdir)
        assert {d.outcome for d in first.values()} == {"ingested"}
        stored = await _stored(factory)
        for sid in ("src-a", "src-b"):
            assert [(r[1], r[2]) for r in stored[sid]] == _expected(kdir, sid)
            assert {(r[3], r[4], r[5]) for r in stored[sid]} == {("fake-hash-384", 384, "c1")}
        row = await _doc(factory, "src-a")
        assert row.status == "ingested" and row.ingestion_version == INGESTION_VERSION
        assert row.embedding_model == "fake-hash-384" and row.chunk_count == len(stored["src-a"])
        assert row.title == "Title src-a" and row.publisher == "Test" and row.error_code is None

        second = await _run(factory, kdir)
        assert {d.outcome for d in second.values()} == {"skipped"}
        assert await _stored(factory) == stored  # same row ids: nothing rewritten

        forced = await _run(factory, kdir, force=True)
        assert {d.outcome for d in forced.values()} == {"ingested"}
        after = await _stored(factory)
        assert [r[1] for r in after["src-a"]] == [r[1] for r in stored["src-a"]]  # deterministic chunk ids
        assert [r[0] for r in after["src-a"]] != [r[0] for r in stored["src-a"]]  # rows replaced
    finally:
        await engine.dispose()


async def test_failed_ingestion_keeps_old_chunks_and_records_error(tmp_path: Path):
    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS)})
    engine, factory = await _factory()
    try:
        await _run(factory, kdir)
        before = await _stored(factory)
        old = await _doc(factory, "src-a")

        (kdir / "documents" / "src-a.md").write_text(_markdown(["FAILME " + PARAS[0]]), encoding="utf-8")
        report = await _run(factory, kdir, embedder=FailingEmbedder())
        assert report["src-a"].outcome == "failed" and report["src-a"].error_code == "embedding_unavailable"
        assert await _stored(factory) == before
        row = await _doc(factory, "src-a")
        assert row.status == "failed" and row.error_code == "embedding_unavailable"
        assert row.sha256 == old.sha256 and row.chunk_count == old.chunk_count  # describes the stored chunks

        (kdir / "documents" / "src-a.md").unlink()
        report = await _run(factory, kdir)
        assert report["src-a"].error_code == "file_missing"
        assert await _stored(factory) == before
    finally:
        await engine.dispose()


async def test_new_document_failure_creates_failed_row_without_chunks(tmp_path: Path):
    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS[:1]), "src-b": "\n\n"})
    engine, factory = await _factory()
    try:
        report = await _run(factory, kdir)
        assert report["src-a"].outcome == "ingested"  # the run continued past nothing; order a, b
        assert report["src-b"].outcome == "failed" and report["src-b"].error_code == "no_extractable_text"
        row = await _doc(factory, "src-b")
        assert row.status == "failed" and row.sha256 is None and row.chunk_count == 0
        assert "src-b" not in await _stored(factory)
    finally:
        await engine.dispose()


async def test_page_limit_is_recorded(tmp_path: Path):
    kdir = tmp_path / "knowledge"
    (kdir / "documents").mkdir(parents=True)
    pages = [[f"Page {n} leak pipe joint subgrade erosion repair inspection.", "Valve water main burst."] for n in (1, 2, 3)]
    _pdf(kdir / "documents" / "src-pdf.pdf", pages)
    (kdir / "sources.json").write_text(json.dumps({"sources": [{
        "id": "src-pdf", "title": "PDF", "local_path": "knowledge/documents/src-pdf.pdf", "domain": "roads"}]}),
        encoding="utf-8")
    engine, factory = await _factory()
    try:
        report = await _run(factory, kdir, KNOWLEDGE_PAGE_LIMITS="src-pdf:2")
        d = report["src-pdf"]
        assert (d.outcome, d.page_limit, d.pages_parsed, d.total_pages) == ("ingested", 2, 2, 3)
        row = await _doc(factory, "src-pdf")
        assert (row.page_limit, row.pages_ingested, row.page_count) == (2, 2, 3)
        async with factory() as session:
            ends = (await session.execute(sa.select(KnowledgeChunk.page_end))).scalars().all()
        assert ends and max(ends) <= 2
        assert "*" in ingest_mod.format_report(SimpleNamespace(
            documents=[d], embedder_init_seconds=None, total_seconds=0.0, peak_rss_mb=None,
            ingestion_version=INGESTION_VERSION, embedding_model="fake"))
    finally:
        await engine.dispose()


async def test_dry_run_writes_nothing(tmp_path: Path):
    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS)})
    engine, factory = await _factory()
    try:
        embedder = FakeEmbedder()
        report = await _run(factory, kdir, embedder=embedder, dry_run=True)
        assert report["src-a"].outcome == "dry_run" and report["src-a"].chunks > 0
        assert embedder.calls == 0
        async with factory() as session:
            for model in (KnowledgeDocument, KnowledgeChunk):
                assert (await session.scalar(sa.select(sa.func.count()).select_from(model))) == 0
    finally:
        await engine.dispose()


def test_cli_dry_run_uses_no_database(tmp_path: Path, monkeypatch, capsys):
    from app.core.config import get_settings
    from app.knowledge import tokenizer

    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS), "src-b": _markdown(PARAS[:1])})
    monkeypatch.setenv("KNOWLEDGE_DIR", str(kdir))
    monkeypatch.setenv("KNOWLEDGE_MIN_CHARS_PER_PAGE", "0")
    monkeypatch.setattr(tokenizer, "get_token_counter", lambda **_: COUNTER)
    get_settings.cache_clear()
    try:
        assert ingest_mod.main(["--dry-run", "--source", "src-b"]) == 0
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert "src-b" in out and "dry_run" in out and "src-a:" not in out
    with pytest.raises(SystemExit):
        ingest_mod.select_sources(load_sources(kdir), ["nope"])


async def test_resume_after_mid_transaction_crash(tmp_path: Path):
    """A crash after the delete and partial inserts rolls back; the rerun completes only what is missing."""
    kdir = _corpus(tmp_path, {"src-a": _markdown(PARAS[:2]), "src-b": _markdown(PARAS), "src-c": _markdown(PARAS[:1])})
    engine, factory = await _factory()
    try:
        await _run(factory, kdir, ingester_cls=Ingester)
        first = await _stored(factory)
        # src-b changes; its insert loop crashes after the first batch of the new chunks.
        (kdir / "documents" / "src-b.md").write_text(_markdown(PARAS[::-1] + PARAS), encoding="utf-8")

        class Crashing(Ingester):
            async def _embed(self, source_id, chunks):
                vectors = await super()._embed(source_id, chunks)
                return vectors[:-1] if source_id == "src-b" else vectors

        original_rows = ingest_mod.INSERT_BATCH_ROWS
        ingest_mod.INSERT_BATCH_ROWS = 2
        try:
            crashed = await _run(factory, kdir, ingester_cls=Crashing)
        finally:
            ingest_mod.INSERT_BATCH_ROWS = original_rows
        assert crashed["src-b"].outcome == "failed"
        assert crashed["src-a"].outcome == crashed["src-c"].outcome == "skipped"
        assert await _stored(factory) == first  # old src-b chunks survived the rollback

        resumed = await _run(factory, kdir)
        assert resumed["src-b"].outcome == "ingested"
        assert resumed["src-a"].outcome == resumed["src-c"].outcome == "skipped"
        after = await _stored(factory)
        assert [(r[1], r[2]) for r in after["src-b"]] == _expected(kdir, "src-b")
        assert after["src-a"] == first["src-a"] and after["src-c"] == first["src-c"]
        assert (await _doc(factory, "src-b")).status == "ingested"
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- property


_paragraph = st.lists(st.sampled_from(WORDS), min_size=1, max_size=45).map(lambda ws: " ".join(ws) + ".")
_content = st.lists(_paragraph, min_size=1, max_size=4).map(_markdown)
# Each run: per document, new content or None (unchanged).
_runs = st.lists(st.tuples(st.one_of(st.none(), _content), st.one_of(st.none(), _content)), min_size=1, max_size=4)


# Feature: 06-knowledge-rag-graph, Property 4: Ingestion idempotence and replacement
@hsettings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(initial=st.tuples(_content, _content), runs=_runs)
def test_property_ingestion_idempotence_and_replacement(tmp_path_factory, initial, runs):
    """**Validates: Requirements 4.2, 4.3**"""
    root = tmp_path_factory.mktemp("p4")
    sids = ("src-x", "src-y")
    kdir = _corpus(root, dict(zip(sids, initial)))

    async def scenario():
        engine, factory = await _factory()
        try:
            await _run(factory, kdir)
            previous = await _stored(factory)
            for edits in runs:
                changed = set()
                for sid, content in zip(sids, edits):
                    path = kdir / "documents" / f"{sid}.md"
                    if content is not None and content != path.read_text(encoding="utf-8"):
                        path.write_text(content, encoding="utf-8")
                        changed.add(sid)
                report = await _run(factory, kdir)
                stored = await _stored(factory)
                for sid in sids:
                    # Stored chunks are exactly the chunks of the current content; nothing older remains.
                    assert [(r[1], r[2]) for r in stored[sid]] == _expected(kdir, sid)
                    if sid in changed:
                        assert report[sid].outcome == "ingested"
                    else:
                        assert report[sid].outcome == "skipped"
                        assert stored[sid] == previous[sid]  # unchanged rows, same ids
                async with factory() as session:
                    total = await session.scalar(sa.select(sa.func.count()).select_from(KnowledgeChunk))
                assert total == sum(len(v) for v in stored.values())
                previous = stored
        finally:
            await engine.dispose()

    asyncio.run(scenario())
