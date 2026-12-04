# Requirements Document

## Introduction

Spec 06 (Phase 4, part 1) turns the collected engineering documents in `knowledge/` into a grounded knowledge base. An audit script checks every file against `knowledge/sources.json` without trusting its claims. An ingestion CLI parses PDF, Markdown and HTML/text, splits documents into section-aware chunks that fit the MiniLM token limit, embeds them locally and stores them in PostgreSQL with pgvector and full-text indexes. A hybrid retriever fuses vector and keyword rankings and abstains when evidence is weak. A small curated knowledge graph, stored as files, links assets, symptoms, failure mechanisms, consequences, departments and actions; every engineering edge cites an excerpt found verbatim in an ingested chunk. Spec 07 consumes the Python interfaces defined here. Retrieved text and graph paths describe possible mechanisms; they never confirm a cause.

## Glossary

- **Source**: An entry in `knowledge/sources.json` describing one document (id, title, publisher, year, URL, local path, domain, sha256, size, licensing, redistribution flag).
- **Auditor**: The script `backend/scripts/audit_knowledge.py`.
- **Ingester**: The ingestion module `app/knowledge/ingest.py` and its CLI.
- **Chunker**: The pure function that splits extracted document text into chunks.
- **Chunk**: A stored text span of one Source with section path, page range, token count, checksums and an embedding.
- **Chunk_ID**: A deterministic identifier of a Chunk derived from its Source, position and text.
- **Token_Budget**: At most 254 MiniLM word-piece tokens of chunk content, so that content plus `[CLS]` and `[SEP]` fits the tokenizer limit of 256.
- **Retriever**: The hybrid search module `app/knowledge/retrieval.py`.
- **RRF**: Reciprocal Rank Fusion, `score = sum(1 / (60 + rank))` over the vector and keyword rankings.
- **Insufficient_Evidence**: A retrieval outcome stating that no chunk met the relevance thresholds.
- **Knowledge_Graph**: The curated nodes and edges in `knowledge/graph/` loaded into a NetworkX MultiDiGraph.
- **Graph_Loader**: The module `app/knowledge/graph.py` that validates and loads the Knowledge_Graph.
- **Excerpt**: A short quotation (at most 300 characters) supporting an edge, which must appear verbatim (after whitespace normalization) in the cited Chunk.
- **Graph_Version**: The schema version plus the SHA256 of the canonical nodes and edges files.

## Requirements

### Requirement 1: Knowledge audit (REQ-K01)

**User Story:** As the team, I want an honest audit of the collected documents, so that we only cite files we have actually checked.

#### Acceptance Criteria

1. WHEN the Auditor runs, THE Auditor SHALL open every Source file, recompute its SHA256 and byte size, and report each mismatch with the recorded `sha256` or `file_size_bytes`.
2. THE Auditor SHALL report missing Source files, files under `knowledge/documents/` that no Source lists, Sources with missing required metadata fields, and duplicate files by identical SHA256 or by near-duplicate extracted text.
3. WHEN a file cannot be parsed, is empty, or yields fewer than the configured minimum extractable characters per page on average, THE Auditor SHALL mark the Source as `invalid`, `empty` or `no_extractable_text` respectively, with the page count and extracted character count.
4. THE Auditor SHALL record each Source's licensing text and `github_redistributable` value as given and SHALL flag the `relevant_chapters_and_pages` field as unverified.
5. THE Auditor SHALL write `knowledge/audit_report.json` and `knowledge/AUDIT.md` and SHALL leave every document and `sources.json` unchanged.
6. THE project SHALL keep document binaries out of version control through `.gitignore`, and SHALL commit `sources.json`, the audit report, the graph files and `knowledge/ACQUISITION.md` listing each Source's URL, local path, size and SHA256.

### Requirement 2: Document parsing (REQ-K02)

**User Story:** As the platform, I want text, headings and page numbers extracted from each document, so that citations point to real locations.

#### Acceptance Criteria

1. THE Ingester SHALL extract text per page from PDF files, and SHALL extract text from Markdown and HTML/plain-text files with page numbers recorded as null.
2. THE Ingester SHALL take title, publisher, URL, year, domain, licensing and redistribution flag only from the Source entry and SHALL leave missing values null.
3. THE Ingester SHALL detect section headings from Markdown `#` headings and from numbered or upper-case heading lines in PDF text, and SHALL record each Chunk's section path.
4. IF a document's average extractable text is below the configured minimum characters per page, THEN THE Ingester SHALL set the document status to `failed` with error code `no_extractable_text` and SHALL store no Chunks for that document.
5. WHERE a page limit is configured for a Source, THE Ingester SHALL ingest only pages up to that limit and SHALL record the limit and the total page count on the document.

### Requirement 3: Token-bounded chunking (REQ-K03)

**User Story:** As the platform, I want every chunk to fit the embedding model, so that no text is silently truncated.

#### Acceptance Criteria

1. THE Chunker SHALL measure chunk length with the MiniLM tokenizer used by the embedder, excluding special tokens.
2. THE Chunker SHALL split text by section first, then by paragraph, sentence and word, targeting 200 tokens with 35 tokens of overlap within a section.
3. THE Chunker SHALL produce Chunks whose content token count is at most the Token_Budget.
4. IF any piece of text cannot be split to fit the Token_Budget, THEN THE Chunker SHALL split the piece at token boundaries so that every Chunk fits the Token_Budget.
5. THE Chunker SHALL assign each Chunk a Chunk_ID and a text SHA256 that are identical for identical input text, Source and chunker version across runs.
6. THE Chunker SHALL record for each Chunk the page range covering the Chunk's text, with page_start not greater than page_end.

### Requirement 4: Idempotent ingestion and storage (REQ-K04)

**User Story:** As the team, I want ingestion that can be rerun safely, so that the knowledge base stays consistent after changes or failures.

#### Acceptance Criteria

1. THE migration `0007` SHALL create `knowledge_documents` and `knowledge_chunks` with a 384-dimension pgvector column, a generated English tsvector column with a GIN index, a unique Chunk_ID and a unique Source id.
2. WHEN a document's SHA256 and the ingestion version match the stored `ingested` record, THE Ingester SHALL skip the document and SHALL report status `skipped`.
3. WHEN a document's SHA256 or the ingestion version changes, or `--force` is given, THE Ingester SHALL replace all Chunks of that document in one transaction.
4. IF ingestion of a document fails, THEN THE Ingester SHALL keep the document's previously stored Chunks, SHALL set status `failed` with an error code, and SHALL continue with the next document.
5. THE Ingester SHALL embed Chunks in batches with the shared embedder and SHALL store the embedding model name, dimensions and chunker version on each Chunk.
6. THE Ingester CLI SHALL accept `--source` to select Sources, `--dry-run` to parse and chunk without writing, and `--force` to re-ingest unchanged documents.
7. WHEN the Ingester finishes, THE Ingester SHALL print per-document status, page count, chunk count, duration, embedding initialization time and peak process memory.

### Requirement 5: Hybrid retrieval (REQ-K05)

**User Story:** As the reasoning engine (Spec 07), I want relevant cited engineering passages for an incident, so that hypotheses are grounded in sources.

#### Acceptance Criteria

1. WHEN `hybrid_search` is called, THE Retriever SHALL rank Chunks by vector cosine distance (default top 12) and by full-text rank (default top 12) and SHALL fuse both rankings with RRF using k = 60.
2. THE Retriever SHALL return at most the requested limit (default 6, allowed 1 to 8) of results ordered by fused score descending.
3. THE Retriever SHALL return for each result the chunk text, Chunk_ID, Source id, title, publisher, URL, section path, page_start, page_end, vector rank, keyword rank and fused score.
4. WHERE domains are given, THE Retriever SHALL boost Chunks of those domains and of `cross_infrastructure`, and SHALL keep Chunks of other domains eligible.
5. THE Retriever SHALL return only Chunks that meet the configured minimum vector similarity or the configured minimum keyword match.
6. IF no Chunk meets the minimum vector similarity or the minimum keyword match, THEN THE Retriever SHALL return Insufficient_Evidence with zero results.
7. THE Retriever SHALL mark every returned chunk text as untrusted data in the result type.
8. THE Retriever SHALL run on PostgreSQL with pgvector and full-text search and on SQLite in tests with in-Python cosine and keyword scoring that follow the same fusion rules.
9. IF the embedding model is unavailable, THEN THE Retriever SHALL return keyword-only results and SHALL record `vector_unavailable` in the result.

### Requirement 6: Curated knowledge graph (REQ-K06)

**User Story:** As an official, I want possible causes and consequences traced through a grounded graph, so that I can see why the system suggests an inspection.

#### Acceptance Criteria

1. THE Knowledge_Graph SHALL store nodes with types asset, symptom, failure_mechanism, consequence, department, inspection_action and repair_action, and edges with types MAY_CAUSE, MAY_INDICATE, AFFECTS, MANAGED_BY, REQUIRES, DEPENDS_ON and MITIGATES, in `knowledge/graph/nodes.json` and `knowledge/graph/edges.json` with a schema version.
2. THE Knowledge_Graph SHALL give every edge a stable id, conditions, an explanation and a verification status of `source_supported`, `curated_conditional` or `unverified`.
3. THE Knowledge_Graph SHALL give every edge other than MANAGED_BY a Source id, a Chunk_ID, a page or section reference and an Excerpt, and SHALL give every MANAGED_BY edge a department code from the department seed.
4. WHEN the Graph_Loader loads the files, THE Graph_Loader SHALL reject duplicate ids, edges that reference unknown nodes, unknown node or edge types, and Source ids absent from `sources.json`.
5. THE project SHALL verify that every Excerpt appears verbatim, after whitespace normalization, in the text of the cited Chunk, using the ingested Chunks in the database or Chunks regenerated deterministically from the local documents.
6. THE Knowledge_Graph SHALL contain at most 60 edges, every edge SHALL pass the Excerpt verification in 6.5, and THE project SHALL report the verified edge count with any shortfall below 30 edges stated as a shortfall.
7. THE Graph_Loader SHALL expose the Spec 05 dependency rules from `as_graph_edges()` as separate background context labelled candidate-only and SHALL keep them out of the engineering edges.
8. THE project SHALL provide a curation script that searches ingested Chunks for a candidate relationship and outputs a draft edge containing the Chunk_ID, pages and an Excerpt copied from the chunk text.

### Requirement 7: Graph traversal (REQ-K07)

**User Story:** As the reasoning engine, I want cycle-safe backward and forward paths, so that I can list possible causes and conditional risks.

#### Acceptance Criteria

1. WHEN `backward_paths` is called with node ids, THE Knowledge_Graph SHALL return paths following causal edges in reverse up to the given depth (default 3, allowed 1 to 5).
2. WHEN `forward_paths` is called with node ids, THE Knowledge_Graph SHALL return paths following causal edges forward up to the given depth.
3. THE Knowledge_Graph SHALL return only simple paths, with no node repeated within a path, and SHALL return each distinct path once.
4. THE Knowledge_Graph SHALL attach to each path step the edge id, type, conditions, explanation, verification status, Source id, Chunk_ID, pages and Excerpt.
5. WHEN `match_nodes` is called with incident text and domains, THE Knowledge_Graph SHALL return symptom and asset nodes whose label or aliases match the text, ranked by match score, with the matched terms.
6. THE Knowledge_Graph SHALL expose `subgraph(node_ids)` and the Graph_Version.

### Requirement 8: Evaluation and verification (REQ-K08)

**User Story:** As the team, I want measured retrieval quality, so that we know whether hybrid search helps.

#### Acceptance Criteria

1. THE project SHALL provide `evaluation/datasets/retrieval_v1.json` with queries labelled with relevant Source ids and Chunk_IDs taken from ingested chunks, plus unrelated and prompt-injection queries labelled as expecting Insufficient_Evidence or no instruction following.
2. THE evaluation script SHALL report Recall@K and MRR for vector-only, keyword-only and hybrid retrieval and the Insufficient_Evidence accuracy, from actual runs.
3. THE project SHALL verify pgvector and full-text retrieval against live PostgreSQL when `CIVICSTEIN_LIVE_DB=1` is set.
4. THE project SHALL record actual ingestion time, embedding initialization time, peak memory, page limits applied and evaluation numbers, including failures and skipped checks, and SHALL report no check as passed unless it was run.

## Out of Scope

- LLM reasoning, root-cause hypotheses, risks, priority scoring, intelligence jobs, API endpoints and frontend screens (Spec 07).
- Database tables `graph_nodes` and `graph_edges` (files are the source of truth in this spec).
- Approximate vector indexes, OCR of scanned documents, and re-downloading or replacing Sources.
