"""Idempotent ingestion of engineering documents (Spec 06, Requirement 4).

    python -m app.knowledge.ingest [--source ID ...] [--dry-run] [--force]

Per document: hash the file, parse, chunk, embed in batches, then one database
transaction that upserts the `knowledge_documents` row, deletes its chunks and
inserts the new ones with multi-row INSERTs. A crash or error before commit
leaves the previous chunks (or nothing) for that document, so a rerun resumes
with every document that is not `ingested` at the current version. Failures
are recorded in a separate transaction (status `failed`, `error_code`) that
keeps the old chunks and the old `sha256`; the run continues.

Memory: one document is processed at a time. Vectors are converted to compact
pgvector literals batch by batch, so the largest manual (about 2,000 chunks)
holds a few MB of strings rather than nested float lists.

Metadata comes only from `knowledge/sources.json`. Logs and output contain
Source ids, counts and timings, never chunk text or connection details.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.timeutil import utcnow
from app.intelligence.embeddings import Embedder, EmbeddingUnavailable
from app.knowledge.chunking import CHUNKER_VERSION, Chunk, ChunkingError, chunk_document
from app.knowledge.metrics import Stopwatch, peak_rss_mb
from app.knowledge.models import EMBEDDING_DIMS, KnowledgeChunk, KnowledgeDocument
from app.knowledge.parsing import ParseError, parse_document, parser_version
from app.knowledge.sources import Source, knowledge_dir, load_sources, parse_page_limits, source_file
from app.knowledge.tokenizer import TokenCounter

INGESTION_VERSION = f"i1+{CHUNKER_VERSION}+{parser_version()}"
INSERT_BATCH_ROWS = 100  # 16 columns per row: 1,600 bind parameters per statement
PROGRESS_EVERY_BATCHES = 10

_VECTOR_TYPE = re.compile(r'^(?:(?:"[^"]+"|[a-z_][a-z0-9_$]*)\.)?vector\(384\)$')
_CHUNK_COLUMNS = (
    "id", "document_id", "chunk_id", "ordinal", "section_path", "page_start", "page_end", "domain", "text",
    "text_sha256", "token_count", "embedding", "embedding_model", "embedding_dims", "chunker_version", "created_at",
)

Log = Callable[[str], None]


class IngestError(Exception):
    """A document failed with a stable error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DatabaseUnavailable(Exception):
    """The database could not be reached; the run is aborted."""


@dataclass
class DocumentReport:
    source_id: str
    outcome: str  # ingested | skipped | failed | dry_run
    pages_parsed: int | None = None
    total_pages: int | None = None
    page_limit: int | None = None
    chunks: int = 0
    max_tokens: int | None = None
    seconds: float = 0.0
    peak_rss_mb: float | None = None
    error_code: str | None = None


@dataclass
class IngestReport:
    documents: list[DocumentReport] = field(default_factory=list)
    embedder_init_seconds: float | None = None
    total_seconds: float = 0.0
    peak_rss_mb: float | None = None
    ingestion_version: str = INGESTION_VERSION
    embedding_model: str | None = None

    @property
    def failed(self) -> list[DocumentReport]:
        return [d for d in self.documents if d.outcome == "failed"]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(format(v, ".8g") for v in vector) + "]"


def _dialect(session: AsyncSession) -> str:
    return session.get_bind().dialect.name


async def _vector_type(session: AsyncSession) -> str:
    """Schema-qualified pgvector type of `knowledge_chunks.embedding` (Supabase: `extensions`)."""
    found = await session.scalar(text(
        "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
        "WHERE a.attrelid = to_regclass('knowledge_chunks') AND a.attname = 'embedding'"
    ))
    if not found or not _VECTOR_TYPE.match(found):
        raise IngestError("db_error")
    return found


def _is_current(row: KnowledgeDocument | None, sha256: str, embedding_model: str) -> bool:
    return (
        row is not None and row.status == "ingested" and row.sha256 == sha256
        and row.ingestion_version == INGESTION_VERSION and row.embedding_model == embedding_model
    )


def _metadata(source: Source, file_size: int | None) -> dict[str, Any]:
    return dict(
        title=source.title, publisher=source.publisher, url=source.url, year=source.year, domain=source.domain,
        licensing=source.licensing, redistributable=bool(source.redistributable), file_size=file_size,
    )


class Ingester:
    """Runs ingestion for a list of Sources. Dependencies are injected for tests."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None, *, embedder: Embedder,
                 counter: TokenCounter | Callable[[], TokenCounter], settings: Any,
                 base_dir: Path | None = None, log: Log | None = None) -> None:
        self.session_factory = session_factory
        self.embedder = embedder
        self._counter = counter
        self.settings = settings
        self.base_dir = base_dir
        self.log = log or (lambda line: None)
        self.page_limits = parse_page_limits(getattr(settings, "KNOWLEDGE_PAGE_LIMITS", ""))
        self.batch_size = int(getattr(settings, "KNOWLEDGE_EMBED_BATCH", 32))
        self._embedder_ready = False
        self.report = IngestReport(embedding_model=embedder.model_name)

    @property
    def counter(self) -> TokenCounter:
        if callable(self._counter) and not hasattr(self._counter, "count"):
            self._counter = self._counter()
        return self._counter  # type: ignore[return-value]

    # ------------------------------------------------------------- run

    async def run(self, sources: Sequence[Source], *, dry_run: bool = False, force: bool = False) -> IngestReport:
        total = Stopwatch()
        for index, source in enumerate(sources, 1):
            self.log(f"[{index}/{len(sources)}] {source.id}: start")
            doc_report = await self._one(source, dry_run=dry_run, force=force)
            doc_report.peak_rss_mb = peak_rss_mb()
            self.report.documents.append(doc_report)
            detail = f" error={doc_report.error_code}" if doc_report.error_code else ""
            self.log(
                f"[{index}/{len(sources)}] {source.id}: {doc_report.outcome} chunks={doc_report.chunks} "
                f"pages={doc_report.pages_parsed}/{doc_report.total_pages} {doc_report.seconds:.1f}s "
                f"peak={doc_report.peak_rss_mb}MB{detail}"
            )
        self.report.total_seconds = total.seconds
        self.report.peak_rss_mb = peak_rss_mb()
        return self.report

    async def _one(self, source: Source, *, dry_run: bool, force: bool) -> DocumentReport:
        watch = Stopwatch()
        report = DocumentReport(source.id, "failed", page_limit=self.page_limits.get(source.id))
        file_size: int | None = None
        try:
            try:
                path = source_file(source, self.base_dir)
            except Exception:  # noqa: BLE001 - invalid local_path is reported as a missing file
                raise IngestError("file_missing") from None
            if not path.is_file():
                raise IngestError("file_missing")
            file_size = path.stat().st_size
            sha256 = file_sha256(path)

            if not dry_run and not force:
                row = await self._load_row(source.id)
                if _is_current(row, sha256, self.embedder.model_name):
                    report.outcome = "skipped"
                    report.chunks = row.chunk_count  # type: ignore[union-attr]
                    report.pages_parsed, report.total_pages = row.pages_ingested, row.page_count  # type: ignore[union-attr]
                    report.seconds = watch.seconds
                    return report

            try:
                doc = parse_document(path, source.id, page_limit=report.page_limit,
                                     min_chars_per_page=self.settings.KNOWLEDGE_MIN_CHARS_PER_PAGE)
            except ParseError as exc:
                raise IngestError(exc.code if exc.code in ("file_missing", "no_extractable_text") else "parse_failed") from None
            report.pages_parsed, report.total_pages = doc.pages_parsed, doc.total_pages
            try:
                chunks = chunk_document(doc, self.counter, self.settings)
            except ChunkingError:
                raise IngestError("token_budget_violation") from None
            del doc
            if not chunks:
                raise IngestError("no_extractable_text")
            if any(not 1 <= c.token_count <= self.settings.KNOWLEDGE_CHUNK_MAX_TOKENS for c in chunks):
                raise IngestError("token_budget_violation")
            report.chunks = len(chunks)
            report.max_tokens = max(c.token_count for c in chunks)
            if file_sha256(path) != sha256:
                raise IngestError("checksum_changed_during_read")

            if dry_run:
                report.outcome = "dry_run"
                report.seconds = watch.seconds
                return report

            vectors = await self._embed(source.id, chunks)
            await self._replace(source, chunks, vectors, sha256=sha256, file_size=file_size,
                                pages_parsed=report.pages_parsed, total_pages=report.total_pages,
                                page_limit=report.page_limit)
            report.outcome = "ingested"
        except IngestError as exc:
            report.error_code = exc.code
        except DatabaseUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - one document never aborts the run
            report.error_code = "db_error" if "sqlalchemy" in type(exc).__module__ else "ingest_failed"
        if report.outcome == "failed" and not dry_run:
            await self._record_failure(source, report.error_code or "ingest_failed", file_size)
        report.seconds = watch.seconds
        return report

    # ------------------------------------------------------------- embedding

    async def _embed(self, source_id: str, chunks: Sequence[Chunk]) -> list[Any]:
        """Embed in batches; returns pgvector literals (PostgreSQL) or float lists (SQLite)."""
        if not self._embedder_ready:
            watch = Stopwatch()
            try:
                await asyncio.to_thread(self.embedder.embed, ["embedder warm-up"])
            except EmbeddingUnavailable:
                raise IngestError("embedding_unavailable") from None
            self.report.embedder_init_seconds = watch.seconds
            self._embedder_ready = True
            self.log(f"embedder ready: {self.embedder.model_name} in {self.report.embedder_init_seconds:.1f}s")
        as_literal = await self._is_postgres()
        out: list[Any] = []
        batches = (len(chunks) + self.batch_size - 1) // self.batch_size
        for number, start in enumerate(range(0, len(chunks), self.batch_size), 1):
            texts = [c.text for c in chunks[start:start + self.batch_size]]
            try:
                vectors = await asyncio.to_thread(self.embedder.embed, texts)
            except EmbeddingUnavailable:
                raise IngestError("embedding_unavailable") from None
            if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIMS for v in vectors):
                raise IngestError("embedding_unavailable")
            out += [_vector_literal(v) for v in vectors] if as_literal else [list(v) for v in vectors]
            if number % PROGRESS_EVERY_BATCHES == 0 or number == batches:
                self.log(f"  {source_id}: embedded batch {number}/{batches}")
        return out

    # ------------------------------------------------------------- persistence

    def _factory(self) -> async_sessionmaker[AsyncSession]:
        if self.session_factory is None:
            raise DatabaseUnavailable("no session factory")
        return self.session_factory

    async def _is_postgres(self) -> bool:
        bind = self._factory().kw.get("bind")
        return bind is not None and bind.dialect.name == "postgresql"

    async def _load_row(self, source_id: str) -> KnowledgeDocument | None:
        from sqlalchemy.exc import InterfaceError, OperationalError

        try:
            async with self._factory()() as session:
                return await session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source_id == source_id))
        except (OSError, ConnectionError, OperationalError, InterfaceError) as exc:
            raise DatabaseUnavailable(type(exc).__name__) from None

    async def _upsert_row(self, session: AsyncSession, source: Source, values: dict[str, Any]) -> KnowledgeDocument:
        row = await session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source_id == source.id))
        now = utcnow()
        if row is None:
            row = KnowledgeDocument(source_id=source.id, created_at=now, **values)
            session.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)
        row.updated_at = now
        await session.flush()
        return row

    async def _replace(self, source: Source, chunks: Sequence[Chunk], vectors: Sequence[Any], *, sha256: str,
                       file_size: int, pages_parsed: int | None, total_pages: int | None,
                       page_limit: int | None) -> None:
        """One transaction: upsert the document row, delete its chunks, insert the new ones."""
        now = utcnow()
        async with self._factory()() as session, session.begin():
            row = await self._upsert_row(session, source, dict(
                **_metadata(source, file_size), sha256=sha256, status="ingested", error_code=None,
                page_count=total_pages, pages_ingested=pages_parsed, page_limit=page_limit,
                chunk_count=len(chunks), ingestion_version=INGESTION_VERSION,
                embedding_model=self.embedder.model_name, last_attempt_at=now, ingested_at=now,
            ))
            await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == row.id))
            postgres = _dialect(session) == "postgresql"
            vector_type = await _vector_type(session) if postgres else None
            for start in range(0, len(chunks), INSERT_BATCH_ROWS):
                rows = [
                    dict(
                        id=uuid.uuid4(), document_id=row.id, chunk_id=c.chunk_id, ordinal=c.ordinal,
                        section_path=c.section_path, page_start=c.page_start, page_end=c.page_end,
                        domain=source.domain, text=c.text, text_sha256=c.text_sha256, token_count=c.token_count,
                        embedding=vectors[start + i], embedding_model=self.embedder.model_name,
                        embedding_dims=self.embedder.dims, chunker_version=c.chunker_version, created_at=now,
                    )
                    for i, c in enumerate(chunks[start:start + INSERT_BATCH_ROWS])
                ]
                if postgres:
                    await session.execute(*_pg_multirow_insert(rows, vector_type))  # type: ignore[arg-type]
                else:
                    await session.execute(insert(KnowledgeChunk).values(rows))

    async def _record_failure(self, source: Source, code: str, file_size: int | None) -> None:
        """Separate transaction: status failed + error code; chunks, sha256 and version stay as they were."""
        try:
            async with self._factory()() as session, session.begin():
                existing = await session.scalar(
                    select(KnowledgeDocument).where(KnowledgeDocument.source_id == source.id))
                values: dict[str, Any] = dict(status="failed", error_code=code[:48], last_attempt_at=utcnow())
                if existing is None:
                    values.update(_metadata(source, file_size))
                await self._upsert_row(session, source, values)
        except DatabaseUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            self.log(f"  {source.id}: could not record failure ({type(exc).__name__})")


def _pg_multirow_insert(rows: Sequence[dict[str, Any]], vector_type: str) -> tuple[Any, dict[str, Any]]:
    """`INSERT ... VALUES (...), (...)` with bound parameters and an explicit vector cast."""
    params: dict[str, Any] = {}
    groups: list[str] = []
    for n, row in enumerate(rows):
        slots = []
        for column in _CHUNK_COLUMNS:
            key = f"{column}_{n}"
            params[key] = row[column]
            slots.append(f"CAST(CAST(:{key} AS text) AS {vector_type})" if column == "embedding" else f":{key}")
        groups.append("(" + ", ".join(slots) + ")")
    sql = f"INSERT INTO knowledge_chunks ({', '.join(_CHUNK_COLUMNS)}) VALUES " + ", ".join(groups)
    return text(sql), params


# ----------------------------------------------------------------- CLI


def select_sources(sources: Sequence[Source], wanted: Sequence[str] | None) -> list[Source]:
    if not wanted:
        return list(sources)
    known = {s.id for s in sources}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        raise SystemExit(f"Unknown --source id(s): {', '.join(unknown)}")
    return [s for s in sources if s.id in set(wanted)]


def format_report(report: IngestReport) -> str:
    header = f"{'source':<44} {'outcome':<9} {'pages':>9} {'chunks':>6} {'maxtok':>6} {'sec':>7} {'peakMB':>7}  error"
    lines = [header, "-" * len(header)]
    for d in report.documents:
        pages = f"{d.pages_parsed if d.pages_parsed is not None else '-'}/{d.total_pages if d.total_pages is not None else '-'}"
        if d.page_limit:
            pages += "*"
        lines.append(
            f"{d.source_id[:44]:<44} {d.outcome:<9} {pages:>9} {d.chunks:>6} {d.max_tokens or '-':>6} "
            f"{d.seconds:>7.1f} {d.peak_rss_mb if d.peak_rss_mb is not None else '-':>7}  {d.error_code or ''}"
        )
    counts: dict[str, int] = {}
    for d in report.documents:
        counts[d.outcome] = counts.get(d.outcome, 0) + 1
    init = f"{report.embedder_init_seconds:.1f}s" if report.embedder_init_seconds is not None else "not loaded"
    lines += [
        "-" * len(header),
        "outcomes: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())),
        f"chunks written: {sum(d.chunks for d in report.documents if d.outcome == 'ingested')}",
        f"ingestion_version={report.ingestion_version} embedding_model={report.embedding_model}",
        f"embedder init: {init}; total: {report.total_seconds:.1f}s; peak memory: {report.peak_rss_mb} MB",
    ]
    if any(d.page_limit for d in report.documents):
        lines.append("* page limit applied (KNOWLEDGE_PAGE_LIMITS)")
    return "\n".join(lines)


async def _main(args: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.intelligence.embeddings import get_embedder
    from app.knowledge.tokenizer import get_token_counter

    settings = get_settings()

    def log(line: str) -> None:
        print(line, flush=True)

    sources = select_sources(load_sources(knowledge_dir(settings)), args.source)
    factory = None
    if not args.dry_run:
        from app.core.database import dispose_engine, get_session_factory

        factory = get_session_factory()
    try:
        ingester = Ingester(factory, embedder=get_embedder(),
                            counter=lambda: get_token_counter(download=True, settings=settings),
                            settings=settings, base_dir=knowledge_dir(settings), log=log)
        try:
            report = await ingester.run(sources, dry_run=args.dry_run, force=args.force)
        except DatabaseUnavailable:
            log("aborted: db_unavailable")
            return 2
        log("")
        log(format_report(report))
        return 1 if report.failed else 0
    finally:
        if factory is not None:
            await dispose_engine()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.knowledge.ingest", description=__doc__.splitlines()[0])
    parser.add_argument("--source", action="append", metavar="ID", help="ingest only this Source id (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="parse and chunk without embedding or writing")
    parser.add_argument("--force", action="store_true", help="re-ingest documents that are unchanged")
    args = parser.parse_args(argv)
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())
