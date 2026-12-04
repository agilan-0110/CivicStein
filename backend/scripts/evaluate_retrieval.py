"""Retrieval evaluation (Spec 06 task 5.1): vector-only, keyword-only and hybrid on the ingested chunks.

Run from `backend/` against the configured database (read-only queries):

    .venv\\Scripts\\python.exe scripts\\evaluate_retrieval.py

Writes `evaluation/results/retrieval_v1.json`. Relevant labels come from verified graph edge
chunk ids (see the dataset note). Metrics: Recall@5, Recall@6 (any relevant chunk in the top k),
MRR (first relevant chunk), source hit@6 (any chunk from a relevant source) and, for negative
queries, insufficient-evidence accuracy. Chunk text is never written to the results.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
REPO = BACKEND.parent
DATASET = REPO / "evaluation" / "datasets" / "retrieval_v1.json"
RESULTS = REPO / "evaluation" / "results" / "retrieval_v1.json"
EDGES = REPO / "knowledge" / "graph" / "edges.json"
METHODS = ("vector", "keyword", "hybrid")


def edge_labels() -> dict[str, tuple[str, str]]:
    doc = json.loads(EDGES.read_text(encoding="utf-8"))
    return {e["id"]: (e["evidence"]["chunk_id"], e["evidence"]["source_id"])
            for e in doc["edges"] if (e.get("evidence") or {}).get("chunk_id")}


async def ranked(session: Any, method: str, query: str, domains: list[str], settings: Any, embedder: Any,
                 limit: int) -> tuple[str, list[tuple[str, str]], list[str]]:
    """(status, [(chunk_id, source_id)], degraded) for one method."""
    from sqlalchemy import select

    from app.knowledge import retrieval as r
    from app.knowledge.models import KnowledgeChunk, KnowledgeDocument

    if method == "hybrid":
        res = await r.hybrid_search(session, query, domains=domains, limit=limit, settings=settings, embedder=embedder)
        return res.status, [(h.chunk_id, h.source_id) for h in res.hits], list(res.degraded)

    cleaned = r.clean_query(query)
    degraded: list[str] = []
    vector: list[Any] = []
    keyword: list[Any] = []
    if method == "vector":
        text, _ = r.truncate_for_embedding(r.normalize_text(cleaned), r._counter())
        try:
            qvec = list((await asyncio.to_thread(embedder.embed, [text]))[0])
        except Exception:  # noqa: BLE001
            return "insufficient_evidence", [], ["vector_unavailable"]
        if session.get_bind().dialect.name == "postgresql":
            vector = await r._pg_vector(session, qvec, embedder.model_name, settings.KNOWLEDGE_VECTOR_K,
                                        settings.KNOWLEDGE_MIN_VECTOR_SIMILARITY)
        else:
            vector, _, _ = await r._sqlite_candidates(session, qvec, embedder.model_name, cleaned, settings)
        vector, _ = r.apply_evidence_gate(vector, [], 0, settings)  # same usable-evidence gate as hybrid
    else:
        terms = r.query_terms(cleaned)
        if session.get_bind().dialect.name == "postgresql":
            keyword, n_lex = (await r._pg_keyword(session, terms, settings.KNOWLEDGE_KEYWORD_K,
                                                  settings.KNOWLEDGE_MIN_KEYWORD_TERMS) if terms else ([], 0))
        else:
            _, keyword, n_lex = await r._sqlite_candidates(session, None, None, cleaned, settings)
        _, keyword = r.apply_evidence_gate([], keyword, n_lex, settings)
    fused = r.fuse(vector, keyword, domains=domains, rrf_k=settings.KNOWLEDGE_RRF_K,
                   boost=settings.KNOWLEDGE_DOMAIN_BOOST, limit=limit)
    ids = [h.chunk_id for h in fused]
    sources = dict((await session.execute(
        select(KnowledgeChunk.chunk_id, KnowledgeDocument.source_id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.chunk_id.in_(ids)))).all()) if ids else {}
    return ("ok" if ids else "insufficient_evidence"), [(i, sources.get(i, "")) for i in ids], degraded


def score(items: list[dict[str, Any]], negatives: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(items) or 1
    r5 = sum(1 for i in items if i["first_relevant_rank"] and i["first_relevant_rank"] <= 5) / n
    r6 = sum(1 for i in items if i["first_relevant_rank"] and i["first_relevant_rank"] <= 6) / n
    mrr = sum(1 / i["first_relevant_rank"] for i in items if i["first_relevant_rank"]) / n
    src = sum(1 for i in items if i["source_hit"]) / n
    neg = sum(1 for i in negatives if i["status"] == "insufficient_evidence") / (len(negatives) or 1)
    by_lang: dict[str, dict[str, float]] = {}
    for lang in sorted({i["lang"] for i in items}):
        sub = [i for i in items if i["lang"] == lang]
        by_lang[lang] = {"queries": len(sub),
                         "recall_at_6": round(sum(1 for i in sub if i["first_relevant_rank"]) / len(sub), 3)}
    return {"recall_at_5": round(r5, 3), "recall_at_6": round(r6, 3), "mrr": round(mrr, 3),
            "source_hit_at_6": round(src, 3), "insufficient_evidence_accuracy": round(neg, 3), "by_language": by_lang}


async def main_async(limit: int) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.core.config import get_settings
    from app.core.database import dispose_engine, get_session_factory
    from app.intelligence.embeddings import get_embedder
    from app.knowledge.models import KnowledgeChunk
    from app.knowledge.retrieval import knowledge_version

    settings = get_settings()
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    labels = edge_labels()
    embedder = get_embedder()
    out: dict[str, Any] = {"dataset": data["dataset"], "synthetic_queries": True, "limit": limit,
                           "embedding_model": getattr(embedder, "model_name", None),
                           "knowledge_version": knowledge_version(getattr(embedder, "model_name", None)),
                           "params": {k: getattr(settings, k) for k in (
                               "KNOWLEDGE_VECTOR_K", "KNOWLEDGE_KEYWORD_K", "KNOWLEDGE_RRF_K",
                               "KNOWLEDGE_MIN_VECTOR_SIMILARITY", "KNOWLEDGE_MIN_KEYWORD_TERMS",
                               "KNOWLEDGE_DOMAIN_BOOST")},
                           "methods": {}}
    try:
        async with get_session_factory()() as session:
            out["database_dialect"] = session.get_bind().dialect.name
            out["chunk_count"] = int(await session.scalar(select(func.count()).select_from(KnowledgeChunk)) or 0)
            if out["chunk_count"] == 0:
                out["skipped"] = "no ingested chunks"
                return out
            for method in METHODS:
                started = time.perf_counter()
                items, negatives = [], []
                for q in data["queries"]:
                    rel = [labels[e] for e in q["relevant_edges"] if e in labels]
                    rel_chunks = {c for c, _ in rel}
                    rel_sources = {s for _, s in rel}
                    status, hits, degraded = await ranked(session, method, q["query"], q["domains"], settings,
                                                          embedder, limit)
                    rank = next((i for i, (c, _) in enumerate(hits, 1) if c in rel_chunks), None)
                    items.append({"id": q["id"], "lang": q["lang"], "status": status, "first_relevant_rank": rank,
                                  "source_hit": any(s in rel_sources for _, s in hits),
                                  "top_chunks": [c for c, _ in hits], "degraded": degraded})
                for q in data["negatives"]:
                    status, hits, degraded = await ranked(session, method, q["query"], q["domains"], settings,
                                                          embedder, limit)
                    negatives.append({"id": q["id"], "status": status, "hits": len(hits), "degraded": degraded})
                out["methods"][method] = {"metrics": score(items, negatives), "queries": items, "negatives": negatives,
                                          "seconds": round(time.perf_counter() - started, 2)}
    finally:
        await dispose_engine()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args(argv)
    result = asyncio.run(main_async(args.limit))
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for method, body in result.get("methods", {}).items():
        print(method, json.dumps({k: v for k, v in body["metrics"].items() if k != "by_language"}))
    if result.get("skipped"):
        print("skipped:", result["skipped"])
    print("wrote", RESULTS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
