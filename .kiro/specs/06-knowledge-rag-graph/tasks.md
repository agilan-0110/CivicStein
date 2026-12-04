# Implementation Plan: Knowledge Base, Hybrid RAG and Knowledge Graph

## Overview

Audit and schema first, then parsing and chunking, then ingestion against Supabase, then hybrid retrieval, then the graph engine and grounded curation, then evaluation. Property and live tests are required in this spec, so no test sub-task is optional.

## Tasks

- [x] 1. Foundations
  - [x] 1.1 Knowledge audit and git policy
    - Implement `backend/scripts/audit_knowledge.py` (checksums, sizes, magic bytes, parse stats, duplicates by hash and shingle Jaccard, unlisted and missing files, missing metadata, licensing, unverified chapter claims, claimed versus actual page counts)
    - Write `knowledge/audit_report.json`, `knowledge/AUDIT.md`, `knowledge/ACQUISITION.md`; add `knowledge/documents/` to `.gitignore`; leave documents and `sources.json` unchanged
    - Run it on the real folder and record discrepancies as found
    - Example tests on a temp directory: mismatched checksum, missing file, unlisted file, duplicate, HTML-in-PDF, blank-page PDF, documents unchanged after the run
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_
  - [x] 1.2 Migration 0007, ORM models, settings and dependencies
    - Pin `pypdf==7.2.0` and `networkx==3.4.2` in `requirements.txt` and install them in `backend/.venv`
    - Add the `KNOWLEDGE_*` settings to `config.py` and placeholders to `.env.example`
    - Create `app/knowledge/models.py` and migration `0007` (vector(384) with schema lookup, generated tsvector, GIN index, checks, unique ids; PostgreSQL-only DDL guarded; downgrade drops tables only)
    - _Requirements: 4.1_

- [x] 2. Parsing, chunking and ingestion
  - [x] 2.1 Parsers, token counter and chunker with property tests
    - Implement `sources.py`, `parsing.py` (pypdf per page, Markdown, HTML, text; heading heuristics; running-header removal; page limits), `tokenizer.py` (fastembed cache `tokenizer.json`, no truncation, no special tokens) and `chunking.py` (`CHUNKER_VERSION`, recursive split, overlap, re-measure, assert, deterministic `chunk_id`)
    - Unit tests: in-test generated PDF, Markdown and HTML fixtures, heading detection, `no_extractable_text`, real tokenizer excludes `[CLS]`/`[SEP]` when cached
    - Property tests (100 examples each): **Property 1: Chunk token bound**, **Property 2: No text lost**, **Property 3: Deterministic chunk identity**
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - [x] 2.2 Ingestion CLI, persistence and live ingestion
    - Implement `app/knowledge/ingest.py` and `metrics.py`: skip logic, per-document transaction replacing chunks, failure path keeping old chunks, batched embeddings with model metadata, `--source`, `--dry-run`, `--force`, per-document report with timing and peak memory
    - Tests on SQLite with `FakeEmbedder`: failed ingestion keeps old chunks, page-limit recording, CLI dry run writes nothing; **Property 4: Ingestion idempotence and replacement**
    - Apply `0007` to Supabase and run full ingestion of all Sources that passed the audit; record actual time, embedder init time, peak memory, chunk counts and any page limit used
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 2.5, 8.4_

- [x] 3. Hybrid retrieval
  - [x] 3.1 Implement `hybrid_search` with PostgreSQL and SQLite paths
    - Implement `app/knowledge/retrieval.py`: vector and keyword candidates, gates, shared pure `fuse()`, domain boost, `insufficient_evidence`, `vector_unavailable` degradation, `RetrievalResult` and `RetrievedChunk` types with `untrusted=True`
    - Property tests: **Property 5: RRF fusion correctness**, **Property 6: Domain preference without exclusion**, **Property 7: Thresholds and abstention**; unit tests for result fields, empty query, limit bounds and embedder failure
    - Live test (`CIVICSTEIN_LIVE_DB=1`): synthetic document ingested and removed in teardown; pgvector and full-text queries return it; tsvector column and GIN index exist
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 8.3_

- [x] 4. Knowledge graph
  - [x] 4.1 Graph loader, validation, traversal and matching
    - Implement `app/knowledge/graph.py`: Pydantic node and edge schemas, validation errors, causal view, cycle-safe bounded DFS with path dedup, `match_nodes`, `subgraph`, `graph_version`/`checksum`, `background_rules` from `as_graph_edges()`, `get_knowledge_graph()` and `reload_knowledge_graph()`
    - Property tests: **Property 8: Graph validation rejects invalid graphs**, **Property 9: Cycle-safe bounded traversal**, **Property 10: Graph files round trip and version stability**, **Property 11: Alias matching**
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.7, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_
  - [x] 4.2 Grounded curation and excerpt verification
    - Implement `scripts/curate_graph_edge.py` and `scripts/verify_graph_excerpts.py` (database or deterministic re-chunk of local documents)
    - Author `knowledge/graph/nodes.json` and `edges.json` (at most 60 edges) from verified excerpts only; MANAGED_BY edges cite the department seed
    - Tests: committed graph loads; every excerpt verified (live database or local documents, skipped with reason otherwise); report the verified edge count and any shortfall below 30
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 6.8_

- [x] 5. Evaluation
  - [x] 5.1 Retrieval dataset, evaluation script and recorded results
    - Write `evaluation/datasets/retrieval_v1.json` from actual ingested chunk text (relevant Source and chunk labels, Tamil or romanized queries, unrelated and prompt-injection queries)
    - Implement `backend/scripts/evaluate_retrieval.py` (vector-only, keyword-only, hybrid; Recall@5, Recall@6, MRR; insufficient-evidence accuracy); run it once with the design defaults; write `evaluation/results/retrieval_v1.json` and update `docs/KIRO_USAGE.md` with measured numbers, failures and skipped checks
    - _Requirements: 8.1, 8.2, 8.4_

- [ ] 6. Checkpoint - Ensure all tests pass
  - Run the full backend test suite and the live tests; ensure all tests pass, ask the user if questions arise.

## Status (2026-12-03)
- 2.2: live ingestion run by the user; read-only check shows Alembic `0008`, 12 documents `ingested`, 6,323 chunks.
- 4.2: graph excerpt verification 45/45 engineering edges (no shortfall below 30).
- 5.1: `evaluation/datasets/retrieval_v1.json` (26 queries, 5 negatives; labels are verified graph-edge chunk ids). Measured on Supabase: hybrid R@5 0.538, R@6 0.615, MRR 0.373; vector R@6 0.577; keyword R@6 0.385; negatives abstained 0/5 (hybrid). Details in `docs/KIRO_USAGE.md`.
- 6: full backend suite 573 passed, 9 skipped. The opt-in live tests (`CIVICSTEIN_LIVE_DB=1`) were not run in this session, so this checkpoint stays open.
## Notes

- Ingestion and evaluation run locally against Supabase; the deployed API only embeds queries.
- Edges are never added to reach a count; an edge exists only if its excerpt is verified in an ingested chunk.
- Phase 7 licensing change: edges citing sources with `github_redistributable: false` (33 of 45 engineering edges) store an independently worded `summary` instead of the verbatim `excerpt`. The loader rejects quotations from restricted sources; verification still checks chunk id, source and pages and that the summary is not verbatim (45/45 pass). Curation still started from verbatim excerpts located in the chunks.
- Spec 07 imports `hybrid_search`, `get_knowledge_graph` and the `KnowledgeGraph` methods named in the design; keep those signatures stable.
- 1.1 and 1.2 run in parallel (`.gitignore` versus `requirements.txt`, `config.py`, `.env.example`). 2.1 and 4.1 run in parallel: the graph engine needs only `sources.json`, not ingested chunks. 4.2 needs ingested chunks and the retriever.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1", "4.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["3.1"] },
    { "id": 4, "tasks": ["4.2"] },
    { "id": 5, "tasks": ["5.1"] },
    { "id": 6, "tasks": ["6"] }
  ]
}
```
