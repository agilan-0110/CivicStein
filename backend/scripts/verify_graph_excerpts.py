"""Verify every engineering edge excerpt in knowledge/graph/edges.json (Spec 06, Requirement 6.5).

Usage (from backend/):
    python scripts/verify_graph_excerpts.py [--backend auto|db|local] [--edges PATH]

For each edge other than MANAGED_BY: the cited chunk exists, its Source id and
page range match the edge evidence, and the excerpt appears verbatim in the
chunk text after whitespace normalization (case-sensitive). `auto` uses the
database when it holds knowledge chunks, else the deterministic local re-chunk
of knowledge/documents (cached under backend/.cache/knowledge_chunks_local/).
The graph schema is validated too. Prints one line per edge; exit code 1 on
any failure (or when a cited document is absent locally), else 0.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.knowledge.excerpts import (  # noqa: E402
    ExcerptCheck,
    LocalChunkCache,
    db_chunk_records,
    engineering_edges,
    verify_against_records,
)
from app.knowledge.sources import knowledge_dir, load_sources  # noqa: E402


def verify_local(edges: list[dict], settings, cache: LocalChunkCache | None = None) -> list[ExcerptCheck]:
    """Verify against the local re-chunk; edges citing an absent document fail with `document_absent`."""
    from app.knowledge.tokenizer import get_token_counter

    base = knowledge_dir(settings)
    cache = cache or LocalChunkCache(settings, get_token_counter(download=True, settings=settings), base_dir=base)
    by_id = {s.id: s for s in load_sources(base)}
    cited = sorted({(e.get("evidence") or {}).get("source_id", "") for e in edges})
    absent: set[str] = set()
    records = {}
    for sid in cited:
        source = by_id.get(sid)
        if source is None or not cache.ensure(source):
            absent.add(sid)
            continue
        records.update({r.chunk_id: r for r in cache.records(sid)})
    checks = verify_against_records(edges, records)
    return [ExcerptCheck(c.edge_id, False, "document_absent")
            if (e.get("evidence") or {}).get("source_id") in absent else c
            for c, e in zip(checks, edges)]


def run(backend: str, edges_path: Path) -> tuple[str, list[dict], list[ExcerptCheck]]:
    from app.core.config import get_settings
    from app.knowledge.graph import load_knowledge_graph

    settings = get_settings()
    load_knowledge_graph(edges_path.parent.parent)  # raises GraphValidationError on schema problems
    edges = engineering_edges(json.loads(edges_path.read_text(encoding="utf-8")))
    if backend in ("db", "auto"):
        ids = [(e.get("evidence") or {}).get("chunk_id") for e in edges]
        try:
            records = asyncio.run(db_chunk_records(ids))
        except Exception as exc:  # noqa: BLE001
            if backend == "db":
                raise SystemExit(f"database unavailable: {type(exc).__name__}") from None
            records = None
        if records is not None:
            return "db", edges, verify_against_records(edges, records)
        if backend == "db":
            raise SystemExit("database has no knowledge chunks")
    return "local", edges, verify_local(edges, settings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("auto", "db", "local"), default="auto")
    parser.add_argument("--edges", type=Path, default=None)
    args = parser.parse_args(argv)
    edges_path = args.edges or knowledge_dir() / "graph" / "edges.json"
    used, edges, checks = run(args.backend, edges_path)
    by_id = {e["id"]: e for e in edges}
    for c in checks:
        ev = by_id[c.edge_id].get("evidence") or {}
        print(f"{'PASS' if c.ok else 'FAIL'} {c.edge_id} {ev.get('source_id')} "
              f"p{ev.get('page_start')}-{ev.get('page_end')} {c.reason}")
    failed = [c for c in checks if not c.ok]
    print(f"backend={used} engineering_edges={len(checks)} passed={len(checks) - len(failed)} failed={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
