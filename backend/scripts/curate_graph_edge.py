"""Search chunks for graph curation and draft verified edges (Spec 06, Requirement 6.8).

Usage (from backend/):
    python scripts/curate_graph_edge.py --build-cache [--source ID ...]
    python scripts/curate_graph_edge.py --query "water main" --query leak [--domain roads] [--any] [--limit 10]
    python scripts/curate_graph_edge.py --chunk-id kc_... --excerpt "..." --type MAY_CAUSE \
        --from failure_mechanism:x --to consequence:y [--status source_supported]
    python scripts/curate_graph_edge.py --show kc_...

Chunks come from the ingested database (`--backend db`), the deterministic local
re-chunk of knowledge/documents (`--backend local`), or `auto` (database when it
holds chunks, else local). Search matches every query term case-insensitively
(`--any` for at least one). The draft mode prints edge JSON only after the
excerpt is found verbatim (whitespace-normalized, case-sensitive) in the chunk;
edges are then authored by hand from that output. Output is for the curator's
terminal; it contains document text but no connection details.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.knowledge.excerpts import (  # noqa: E402
    ChunkRecord,
    LocalChunkCache,
    db_chunk_records,
    excerpt_in_text,
    normalize_ws,
)
from app.knowledge.sources import knowledge_dir, load_sources  # noqa: E402

SNIPPET_CHARS = 360


def _local_cache(settings) -> LocalChunkCache:
    from app.knowledge.tokenizer import get_token_counter

    return LocalChunkCache(settings, get_token_counter(download=True, settings=settings),
                           base_dir=knowledge_dir(settings))


def load_records(backend: str, settings, source_ids: list[str] | None = None) -> tuple[str, dict[str, ChunkRecord]]:
    """(backend used, chunk_id -> record). `auto` prefers a non-empty database."""
    if backend in ("db", "auto"):
        try:
            records = asyncio.run(db_chunk_records())
        except Exception as exc:  # noqa: BLE001 - unreachable database falls back in auto mode
            if backend == "db":
                raise SystemExit(f"database unavailable: {type(exc).__name__}") from None
            records = None
        if records:
            if source_ids:
                records = {k: v for k, v in records.items() if v.source_id in source_ids}
            return "db", records
        if backend == "db":
            raise SystemExit("database has no knowledge chunks")
    sources = [s for s in load_sources(knowledge_dir(settings)) if not source_ids or s.id in source_ids]
    cache = _local_cache(settings)
    for s in sources:
        if not cache.is_fresh(s):
            print(f"[local] {s.id}: cache missing or stale; building (may take minutes)", file=sys.stderr)
            cache.ensure(s)
    return "local", {r.chunk_id: r for r in cache.all_records(sources)}


def search(records: dict[str, ChunkRecord], terms: list[str], *, require_all: bool = True,
           domains: dict[str, str] | None = None, domain: str | None = None, limit: int = 10) -> list[ChunkRecord]:
    lowered = [t.lower() for t in terms if t.strip()]
    hits: list[tuple[int, str, ChunkRecord]] = []
    for rec in records.values():
        if domain and domains and domains.get(rec.source_id) != domain:
            continue
        text = normalize_ws(rec.text).lower()
        matched = sum(1 for t in lowered if t in text)
        if matched and (matched == len(lowered) or not require_all):
            hits.append((-matched, rec.chunk_id, rec))
    hits.sort(key=lambda h: (h[0], h[2].source_id, h[2].ordinal))
    return [h[2] for h in hits[:limit]]


def _print_hit(rec: ChunkRecord, full: bool = False) -> None:
    text = normalize_ws(rec.text)
    print(f"{rec.chunk_id}  {rec.source_id}  pages={rec.page_start}-{rec.page_end}  ord={rec.ordinal}")
    print(f"  section: {rec.section_path}")
    print(f"  text: {text if full else text[:SNIPPET_CHARS]}")
    print()


def draft_edge(rec: ChunkRecord, *, excerpt: str, edge_type: str, source: str, target: str,
               status: str) -> dict:
    if not excerpt_in_text(excerpt, rec.text):
        raise SystemExit("excerpt NOT found verbatim in the chunk text; no draft written")
    if len(normalize_ws(excerpt)) > 300:
        raise SystemExit("excerpt is longer than 300 characters")
    return {
        "id": "e-???", "type": edge_type, "source": source, "target": target,
        "conditions": [], "explanation": "", "verification_status": status,
        "evidence": {"source_id": rec.source_id, "chunk_id": rec.chunk_id, "page_start": rec.page_start,
                     "page_end": rec.page_end, "section": rec.section_path, "excerpt": normalize_ws(excerpt)},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("auto", "db", "local"), default="auto")
    parser.add_argument("--build-cache", action="store_true", help="build the local re-chunk cache and exit")
    parser.add_argument("--source", action="append", help="restrict to Source id (repeatable)")
    parser.add_argument("--query", action="append", default=[], help="search term (repeatable)")
    parser.add_argument("--any", action="store_true", help="match any term instead of all")
    parser.add_argument("--domain")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--show", metavar="CHUNK_ID", help="print one chunk in full")
    parser.add_argument("--chunk-id")
    parser.add_argument("--excerpt")
    parser.add_argument("--type", default="MAY_CAUSE")
    parser.add_argument("--from", dest="from_node", default="")
    parser.add_argument("--to", dest="to_node", default="")
    parser.add_argument("--status", default="source_supported")
    args = parser.parse_args(argv)

    from app.core.config import get_settings

    settings = get_settings()
    if args.build_cache:
        cache = _local_cache(settings)
        for s in load_sources(knowledge_dir(settings)):
            if args.source and s.id not in args.source:
                continue
            if not cache.document_available(s):
                print(f"{s.id}: document absent", flush=True)
            elif cache.is_fresh(s):
                print(f"{s.id}: fresh", flush=True)
            else:
                print(f"{s.id}: built {cache.build(s)} chunks", flush=True)
        return 0

    used, records = load_records(args.backend, settings, args.source)
    print(f"[backend={used} chunks={len(records)}]", file=sys.stderr)
    if args.show:
        rec = records.get(args.show)
        if rec is None:
            print("chunk not found")
            return 1
        _print_hit(rec, full=True)
        return 0
    if args.chunk_id:
        rec = records.get(args.chunk_id)
        if rec is None or not args.excerpt:
            print("need an existing --chunk-id and --excerpt")
            return 1
        print(json.dumps(draft_edge(rec, excerpt=args.excerpt, edge_type=args.type, source=args.from_node,
                                    target=args.to_node, status=args.status), indent=2, ensure_ascii=False))
        return 0
    domains = {s.id: s.domain for s in load_sources(knowledge_dir(settings))}
    for rec in search(records, args.query, require_all=not args.any, domains=domains, domain=args.domain,
                      limit=args.limit):
        _print_hit(rec)
    return 0


if __name__ == "__main__":
    sys.exit(main())
