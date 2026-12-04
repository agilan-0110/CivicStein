"""Excerpt verification and chunk lookup for graph curation (Spec 06, Requirements 6.5, 6.8).

An Excerpt supports an edge only when it appears verbatim in the cited Chunk
after whitespace normalization (case-sensitive). Chunks come from one of two
backends that give identical `chunk_id`s for identical input:

- `db`: the ingested `knowledge_chunks` rows;
- `local`: a deterministic re-chunk of `knowledge/documents/**` with the same
  parser, chunker, tokenizer and settings that ingestion uses.

The local re-chunk is cached per Source in JSONL files under
`backend/.cache/knowledge_chunks_local/` (gitignored). Each file starts with a
header recording the document SHA256, ingestion version, token counter and
chunk settings; a cache file is rebuilt when any of those differ. Chunk text is
never logged; the cache holds the same text ingestion stores in the database.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.knowledge.chunking import chunk_document
from app.knowledge.ingest import INGESTION_VERSION, file_sha256
from app.knowledge.parsing import parse_document
from app.knowledge.sources import Source, parse_page_limits, source_file
from app.knowledge.tokenizer import TokenCounter

CACHE_FORMAT = "lc1"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache" / "knowledge_chunks_local"
_WS = re.compile(r"\s+")


def normalize_ws(text: str) -> str:
    """Collapse every whitespace run to one space and strip (case and punctuation kept)."""
    return _WS.sub(" ", text or "").strip()


def excerpt_in_text(excerpt: str, text: str) -> bool:
    """True when the whitespace-normalized excerpt is a non-empty substring of the normalized text."""
    needle = normalize_ws(excerpt)
    return bool(needle) and needle in normalize_ws(text)


@dataclass(frozen=True)
class ChunkRecord:
    chunk_id: str
    source_id: str
    ordinal: int
    section_path: str | None
    page_start: int | None
    page_end: int | None
    text: str


def _chunk_settings(settings: Any) -> dict[str, int]:
    return {
        "target": int(settings.KNOWLEDGE_CHUNK_TARGET_TOKENS),
        "overlap": int(settings.KNOWLEDGE_CHUNK_OVERLAP_TOKENS),
        "max": int(settings.KNOWLEDGE_CHUNK_MAX_TOKENS),
        "min_chars_per_page": int(settings.KNOWLEDGE_MIN_CHARS_PER_PAGE),
    }


class LocalChunkCache:
    """Deterministic local re-chunk of Source documents, cached per Source."""

    def __init__(self, settings: Any, counter: TokenCounter, *, base_dir: Path | None = None,
                 cache_dir: Path | None = None) -> None:
        self.settings = settings
        self.counter = counter
        self.base_dir = base_dir
        self.cache_dir = cache_dir or DEFAULT_CACHE_DIR
        self.page_limits = parse_page_limits(getattr(settings, "KNOWLEDGE_PAGE_LIMITS", ""))

    def _path(self, source_id: str) -> Path:
        return self.cache_dir / f"{source_id}.jsonl"

    def _expected_header(self, source: Source, sha256: str) -> dict[str, Any]:
        return {
            "kind": "header", "format": CACHE_FORMAT, "source_id": source.id, "file_sha256": sha256,
            "ingestion_version": INGESTION_VERSION, "counter": self.counter.name,
            "settings": _chunk_settings(self.settings), "page_limit": self.page_limits.get(source.id),
        }

    def document_available(self, source: Source) -> bool:
        try:
            return source_file(source, self.base_dir).is_file()
        except Exception:  # noqa: BLE001 - invalid local_path counts as absent
            return False

    def is_fresh(self, source: Source) -> bool:
        path = self._path(source.id)
        if not path.is_file() or not self.document_available(source):
            return False
        with path.open("r", encoding="utf-8") as fh:
            first = fh.readline()
        try:
            header = json.loads(first)
        except ValueError:
            return False
        sha = file_sha256(source_file(source, self.base_dir))
        return header == self._expected_header(source, sha)

    def build(self, source: Source) -> int:
        """Parse and chunk one Source exactly as ingestion does; write its cache file atomically."""
        path = source_file(source, self.base_dir)
        sha = file_sha256(path)
        doc = parse_document(path, source.id, page_limit=self.page_limits.get(source.id),
                             min_chars_per_page=self.settings.KNOWLEDGE_MIN_CHARS_PER_PAGE)
        chunks = chunk_document(doc, self.counter, self.settings)
        if file_sha256(path) != sha:
            raise RuntimeError(f"{source.id}: document changed while it was read")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix=f".{source.id}.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self._expected_header(source, sha), ensure_ascii=False) + "\n")
            for c in chunks:
                record = ChunkRecord(c.chunk_id, c.source_id, c.ordinal, c.section_path, c.page_start,
                                     c.page_end, c.text)
                fh.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        os.replace(tmp, self._path(source.id))
        return len(chunks)

    def ensure(self, source: Source) -> bool:
        """Build the cache file when stale. Returns False when the document is absent."""
        if not self.document_available(source):
            return False
        if not self.is_fresh(source):
            self.build(source)
        return True

    def records(self, source_id: str) -> Iterator[ChunkRecord]:
        path = self._path(source_id)
        if not path.is_file():
            return
        with path.open("r", encoding="utf-8") as fh:
            fh.readline()  # header
            for line in fh:
                if line.strip():
                    yield ChunkRecord(**json.loads(line))

    def all_records(self, sources: Iterable[Source]) -> Iterator[ChunkRecord]:
        for source in sources:
            yield from self.records(source.id)


@dataclass(frozen=True)
class ExcerptCheck:
    edge_id: str
    ok: bool
    reason: str  # ok | chunk_not_found | source_mismatch | pages_mismatch | excerpt_not_found | document_absent


def check_edge_evidence(edge_id: str, evidence: dict[str, Any], chunk: ChunkRecord | None) -> ExcerptCheck:
    """Compare one engineering edge's evidence with the chunk it cites."""
    if chunk is None:
        return ExcerptCheck(edge_id, False, "chunk_not_found")
    if chunk.source_id != evidence.get("source_id"):
        return ExcerptCheck(edge_id, False, "source_mismatch")
    if (evidence.get("page_start"), evidence.get("page_end")) != (chunk.page_start, chunk.page_end):
        return ExcerptCheck(edge_id, False, "pages_mismatch")
    if evidence.get("summary") and not evidence.get("excerpt"):
        # Restricted sources carry an independently worded summary instead of a quotation. The cited chunk,
        # source and pages are still checked; the summary must not reproduce the chunk verbatim.
        if excerpt_in_text(evidence["summary"], chunk.text):
            return ExcerptCheck(edge_id, False, "summary_is_verbatim")
        return ExcerptCheck(edge_id, True, "ok_summary")
    if not excerpt_in_text(evidence.get("excerpt", ""), chunk.text):
        return ExcerptCheck(edge_id, False, "excerpt_not_found")
    return ExcerptCheck(edge_id, True, "ok")


def engineering_edges(edges_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Edges that cite a Source chunk (every edge type except MANAGED_BY)."""
    return [e for e in edges_doc.get("edges", []) if e.get("type") != "MANAGED_BY"]


def verify_against_records(edges: Sequence[dict[str, Any]], records: dict[str, ChunkRecord]) -> list[ExcerptCheck]:
    return [check_edge_evidence(e["id"], e.get("evidence") or {}, records.get((e.get("evidence") or {}).get("chunk_id")))
            for e in edges]


async def db_chunk_records(chunk_ids: Sequence[str] | None = None) -> dict[str, ChunkRecord] | None:
    """Chunks from the configured database; None when the knowledge tables are absent or empty."""
    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.config import get_settings
    from app.knowledge.models import KnowledgeChunk, KnowledgeDocument

    engine = create_async_engine(get_settings().database_url, poolclass=NullPool, hide_parameters=True,
                                 connect_args={"timeout": 15})
    try:
        async with engine.connect() as conn:
            try:
                total = await conn.scalar(select(func.count()).select_from(KnowledgeChunk))
            except Exception:  # noqa: BLE001 - table missing (migration 0007 not applied)
                return None
            if not total:
                return None
            stmt = select(KnowledgeChunk.chunk_id, KnowledgeDocument.source_id, KnowledgeChunk.ordinal,
                          KnowledgeChunk.section_path, KnowledgeChunk.page_start, KnowledgeChunk.page_end,
                          KnowledgeChunk.text).join(KnowledgeDocument,
                                                    KnowledgeDocument.id == KnowledgeChunk.document_id)
            if chunk_ids is not None:
                stmt = stmt.where(KnowledgeChunk.chunk_id.in_(list(chunk_ids)))
            rows = (await conn.execute(stmt)).all()
            return {r[0]: ChunkRecord(*r) for r in rows}
    finally:
        await engine.dispose()
