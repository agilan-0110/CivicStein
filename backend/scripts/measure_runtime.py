"""Measure startup time and peak memory of the production code path (Phase 7 resource check).

Steps: import and create the app, load the curated graph, load the MiniLM model, embed one query and run one
read-only hybrid search against the configured database. Prints timings and peak memory only.

Run from backend/:  python -m scripts.measure_runtime
"""

from __future__ import annotations

import asyncio
import time


def main() -> None:
    from app.knowledge.metrics import peak_rss_mb as peak_memory_mb

    t0 = time.perf_counter()
    from app.main import create_app

    create_app()
    t_app = time.perf_counter()
    print(f"app import + create_app: {t_app - t0:.1f} s, peak {peak_memory_mb():.0f} MB")

    from app.knowledge.graph import get_knowledge_graph

    graph = get_knowledge_graph()
    t_graph = time.perf_counter()
    print(f"graph load ({graph.status}, {len(graph.nodes)} nodes, {len(graph.edges)} edges): "
          f"{t_graph - t_app:.2f} s, peak {peak_memory_mb():.0f} MB")

    from app.intelligence.embeddings import get_embedder

    embedder = get_embedder()
    vec = embedder.embed(["water main leak under the road"])[0]
    t_model = time.perf_counter()
    print(f"embedding model load + first embed ({len(vec)} dims): {t_model - t_graph:.1f} s, "
          f"peak {peak_memory_mb():.0f} MB")

    async def search() -> int:
        from app.core.database import dispose_engine, get_session_factory
        from app.knowledge.retrieval import hybrid_search

        async with get_session_factory()() as session:
            result = await hybrid_search(session, "water main leak softening the road subgrade")
        await dispose_engine()
        return len(result.hits)

    hits = asyncio.run(search())
    print(f"hybrid search: {hits} hits in {time.perf_counter() - t_model:.1f} s, peak {peak_memory_mb():.0f} MB")


if __name__ == "__main__":
    main()
