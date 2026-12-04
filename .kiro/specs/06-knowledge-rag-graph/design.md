# Design Document

## Overview

New package `app/knowledge/` with `sources.py` (sources.json loader), `parsing.py` (PDF, Markdown, HTML/text), `tokenizer.py` (MiniLM token counting), `chunking.py` (pure chunker), `models.py` (ORM), `ingest.py` (CLI `python -m app.knowledge.ingest`), `retrieval.py` (hybrid search), `graph.py` (loader, validation, traversal, matching) and `metrics.py` (timing and peak memory). Scripts: `backend/scripts/audit_knowledge.py`, `curate_graph_edge.py`, `verify_graph_excerpts.py`, `evaluate_retrieval.py`. Migration `0007` creates `knowledge_documents` and `knowledge_chunks`. Curated files: `knowledge/graph/nodes.json`, `knowledge/graph/edges.json`.

Ingestion runs as a developer CLI against Supabase, not as a `processing_jobs` job: existing jobs are complaint-bound (`complaint_id` key), and loading 1,800 PDF pages on the 512 MB Render instance is unnecessary. The deployed API only embeds short queries.

Spec 07 consumes exactly these interfaces (stable names):

```python
# app/knowledge/retrieval.py
async def hybrid_search(session: AsyncSession, query: str, *, domains: Sequence[str] | None = None,
                        limit: int | None = None) -> RetrievalResult
# app/knowledge/graph.py
def get_knowledge_graph() -> KnowledgeGraph          # lazy, cached, loaded from files
class KnowledgeGraph:
    graph_version: str                                # "1:<sha256[:16]>"
    checksum: str                                     # full sha256 of canonical nodes+edges
    def match_nodes(self, text: str, domains: Sequence[str] | None = None, *, limit: int = 10) -> list[NodeMatch]
    def backward_paths(self, node_ids: Sequence[str], depth: int = 3) -> list[GraphPath]   # possible causes
    def forward_paths(self, node_ids: Sequence[str], depth: int = 3) -> list[GraphPath]    # conditional risks
    def subgraph(self, node_ids: Sequence[str]) -> SubgraphView                            # nodes, all incident edges incl. REQUIRES/MANAGED_BY/MITIGATES
    background_rules: dict[str, object]               # Spec 05 as_graph_edges(), candidate_only
def reload_knowledge_graph() -> KnowledgeGraph        # tests and curation
```

## Architecture

```mermaid
flowchart LR
    S[sources.json] --> A[audit_knowledge.py] --> R[(audit_report.json, AUDIT.md, ACQUISITION.md)]
    S --> P[parse: pypdf per page / md / html]
    D[documents/*] --> P
    P --> C[chunk: section-aware, MiniLM tokens <= 254]
    C --> E[embed: get_embedder batches of 32]
    E --> DB[(knowledge_documents, knowledge_chunks: vector 384 + tsvector GIN)]
    Q[query + domains] --> V[vector top 12: embedding <=> q]
    Q --> K[keyword top 12: websearch_to_tsquery + ts_rank_cd]
    DB --> V & K
    V & K --> F[RRF k=60, domain boost, thresholds] --> RR[RetrievalResult or insufficient_evidence]
    G[graph/nodes.json, edges.json] --> L[load + validate] --> NX[NetworkX MultiDiGraph]
    DB -.excerpt check.-> L
```

## Components and Interfaces

### Audit (`backend/scripts/audit_knowledge.py`)

- For each Source: exists, actual size and SHA256 versus recorded, magic-byte check (`%PDF-` for `.pdf`; an HTML body in a `.pdf` is `invalid`), parse with the same parsers as ingestion, page count, total and average extracted characters per page, count of pages under 50 characters, PDF `/Title` metadata (informational only).
- Status per Source: `ok`, `missing`, `checksum_mismatch`, `size_mismatch`, `invalid`, `empty`, `no_extractable_text` (average below `KNOWLEDGE_MIN_CHARS_PER_PAGE`, default 200). Several issues can be listed.
- Cross-checks: files under `documents/` not listed; required fields (`id`, `title`, `publisher`, `source_url`, `local_path`, `domain`, `sha256`, `file_size_bytes`, `licensing_and_redistribution`, `github_redistributable`) missing or empty; duplicate SHA256; near-duplicate text by Jaccard similarity of hashed 5-word shingles at or above 0.9; claimed "Total N PDF pages" versus actual page count (reported, never corrected).
- `relevant_chapters_and_pages` is copied with `"verified": false`. `failed_downloads` from metadata is copied.
- Writes `knowledge/audit_report.json` (with `generated_at`, auditor version, parser versions), `knowledge/AUDIT.md` and `knowledge/ACQUISITION.md` (per Source: title, publisher, URL, local path, recorded and measured size and SHA256, licensing, redistribution flag, and the `Get-FileHash` / `sha256sum` command to verify). Read-only on documents and `sources.json`.

**Git policy (decision).** Add `knowledge/documents/` to `.gitignore` and commit only `sources.json`, `README.md`, the audit outputs, `ACQUISITION.md` and `graph/`. Rationale: 9 of 12 Sources are not cleared for redistribution; the 3 public-domain PDFs total about 21.6 MB (FHWA alone 16 MB), which bloats the repository without adding reproducibility that URLs plus checksums do not already give; one ignore rule cannot leak a restricted file by mistake. Excerpts of at most 300 characters in `edges.json` are short attributed quotations for citation.

### Parsing (`app/knowledge/parsing.py`)

- **PDF: `pypdf==7.2.0`** (BSD-3, pure Python, latest offered for the venv's Python 3.10.11 and compatible with 3.12). Chosen over pdfplumber (pulls pdfminer.six, slower and heavier) and PyMuPDF (AGPL). Pages are extracted one at a time with `page.extract_text()` and released, so memory stays bounded for the 500 and 598 page manuals. Neither `pypdf` nor `networkx` is installed yet; both are added to `requirements.txt`.
- **Markdown**: lines; `#` headings give the section path. **HTML**: stdlib `html.parser` collecting text and `h1`–`h4` headings, dropping `script`/`style`. **Text**: paragraphs. Page numbers are null for non-PDF.
- Output: `ParsedDocument(source_id, pages: list[PageText(page_no, text)], total_pages, pages_parsed, parser_version)`.
- **Heading heuristics (PDF)**: a line is a heading when it is 3–90 characters, has at most 12 words, does not end with `.`/`,`/`;`, and matches `^(chapter|section|part|annex|appendix)\b`, or `^\d+(\.\d+){0,3}\s+[A-Z]`, or is mostly upper case with at least 2 letters words. Numbering depth sets the path level (`4.4.2` is level 3). Running headers repeated on more than 30% of pages are dropped before detection.
- Text cleanup: NFC, de-hyphenate line-end `-\n` joins, collapse whitespace, keep original casing.

### Tokenizer (`app/knowledge/tokenizer.py`)

- Verified in code: fastembed `load_tokenizer` (`fastembed/common/preprocessor_utils.py`) calls `enable_truncation(max_length=min(model_max_length, max_length))`; the cached `tokenizer_config.json` has `model_max_length: 256`, `tokenizer.json` has truncation `max_length: 256` and a `TemplateProcessing` post-processor that adds `[CLS]` and `[SEP]`. So content above 254 tokens would be silently truncated by fastembed; the budget is 254.
- `get_token_counter()` loads `tokenizer.json` from the fastembed cache snapshot (`EMBEDDING_CACHE_DIR/models--qdrant--all-MiniLM-L6-v2-onnx/snapshots/*/tokenizer.json`) with `tokenizers.Tokenizer.from_file`, calls `no_truncation()`, and counts `len(encode(text, add_special_tokens=False).ids)`. If the file is missing it triggers the model download through the embedder once, then retries. `tokenizers` is already installed as a fastembed dependency.
- Tests inject a `TokenCounter` protocol; a deterministic `WhitespacePunctTokenizer` is used when the real file is absent. The budget property holds for any counter because the chunker measures with the counter it is given.

### Chunking (`app/knowledge/chunking.py`, pure, `CHUNKER_VERSION = "c1"`)

1. Group page text into sections by detected headings; a section keeps its heading path and per-character page offsets.
2. Within a section, split recursively: paragraphs (`\n\n`), then sentences (`(?<=[.!?])\s+`), then words, then token windows (decode of token id slices) for any single word above budget.
3. Greedy pack pieces up to `target=200` tokens; start the next chunk with the trailing pieces of the previous chunk totalling at most `overlap=35` tokens (sentence level, word level if one sentence is longer). Overlap never crosses a section boundary.
4. Re-measure the assembled chunk text with the counter; if it exceeds `max=254` (joins can change tokenization), split that chunk again by words. A final `assert count <= max` guards before embedding; a failure is a bug, never a truncation.
5. `page_start`/`page_end` come from the offsets of the first and last character of the chunk.
6. `text_sha256 = sha256(text)`; `chunk_id = "kc_" + sha256(f"{source_id}|{CHUNKER_VERSION}|{ordinal}|{page_start}|{page_end}|{text_sha256}").hexdigest()[:32]`. Identical input gives identical ids; the ordinal keeps repeated identical text distinct.

### Ingestion (`app/knowledge/ingest.py`)

- `INGESTION_VERSION = f"i1+{CHUNKER_VERSION}+{parser_version}"`. A document is `skipped` when the stored row has status `ingested`, the same `sha256`, `ingestion_version` and `embedding_model`, unless `--force`.
- Per document: hash file → parse → chunk → embed in batches of `KNOWLEDGE_EMBED_BATCH` (32) via `asyncio.to_thread(get_embedder().embed, ...)` → one transaction: upsert `knowledge_documents`, `DELETE` its chunks, bulk insert new chunks (PostgreSQL through `CAST(... AS <schema>.vector(384))`, schema looked up from `pg_attribute` as in `embeddings._vector_type`), set `ingested`. Any exception rolls back that transaction, then a separate transaction sets `status='failed'`, `error_code` (`file_missing`, `checksum_changed_during_read`, `parse_failed`, `no_extractable_text`, `embedding_unavailable`, `token_budget_violation`, `db_error`) and leaves the old chunks and old `sha256` intact; the run continues.
- The stored `sha256` always describes the stored chunks. Metadata values come only from `sources.json`.
- `KNOWLEDGE_PAGE_LIMITS` (e.g. `fhwa-nhi-05-037-geotech-pavements:300`) is empty by default. Page limits are set only if a full run exceeds time or memory, and the limit and total pages are stored and reported.
- CLI: `python -m app.knowledge.ingest [--source ID ...] [--dry-run] [--force]`. Output table per document: outcome (`ingested`, `skipped`, `failed`, `dry_run`), pages parsed/total, chunks, max token count, seconds; plus embedder init seconds, total seconds and peak memory (`metrics.peak_rss_mb()` from `resource.getrusage` on POSIX or `GetProcessMemoryInfo` via `ctypes` on Windows; no psutil dependency). Logs never contain chunk text beyond ids.

### Retrieval (`app/knowledge/retrieval.py`)

- Query normalization: NFC, collapse whitespace; for embedding, `normalize_text` from `embeddings.py`, truncated explicitly to 254 tokens with `query_truncated=True` recorded.
- **Vector (PostgreSQL)**: `SELECT chunk_id, 1 - (embedding <=> CAST(:q AS vector)) AS sim ... ORDER BY embedding <=> CAST(:q AS vector) LIMIT :kv`. Exact scan; no ivfflat/HNSW (decision): the corpus is a few thousand chunks (estimate 5,000–9,000 × 384 floats ≈ 8–14 MB), an exact scan is milliseconds, IVFFlat needs post-load training and loses recall at small list counts, and exact results keep evaluation reproducible.
- **Keyword (PostgreSQL)**: extract up to 16 words matching `[\w-]{2,}` from the query, join with ` or `, pass as a bound parameter to `websearch_to_tsquery('english', :q)` (never raises on user input; `or` avoids the AND semantics that make long incident text match nothing); rank `ts_rank_cd(search_tsv, q, 32)`. Query lexemes come from one `SELECT array(SELECT lexeme FROM unnest(to_tsvector('english', :q)))` (at most 16); coverage per candidate is `(SELECT count(*) FROM unnest(CAST(:lexemes AS text[])) l WHERE search_tsv @@ plainto_tsquery('simple', l))`, all bound parameters. Top `KNOWLEDGE_KEYWORD_K`.
- **Gates**: vector hit if `sim >= KNOWLEDGE_MIN_VECTOR_SIMILARITY` (0.35); keyword hit if matched lexemes `>= min(KNOWLEDGE_MIN_KEYWORD_TERMS (2), lexemes in query)` and rank `> 0`. Chunks meeting neither gate are dropped before fusion. Defaults are fixed in this design before any evaluation run and are not tuned on `retrieval_v1.json`; any later change is recorded with both results.
- **RRF**: `fused = sum over methods where the chunk passed the gate of 1 / (60 + rank)`, rank 1-based within that method's gated list; then `× KNOWLEDGE_DOMAIN_BOOST` (1.2) when the chunk domain is in `domains` or is `cross_infrastructure`. Ties broken by chunk_id. Return top `limit` (default 6, 1–8).
- **SQLite fallback**: Python cosine over JSON vectors; keyword score = BM25-lite over lowercase word tokens minus a small English stopword list and plural `s` stripping; same gates and fusion code (`fuse()` is shared and pure).
- Embedder failure (`EmbeddingUnavailable`) → keyword-only with `degraded=["vector_unavailable"]`.

```python
@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str; source_id: str; title: str; publisher: str | None; url: str | None
    domain: str; section_path: str | None; page_start: int | None; page_end: int | None
    text: str; untrusted: Literal[True]      # retrieved text is data, never instructions
    vector_rank: int | None; vector_similarity: float | None
    keyword_rank: int | None; keyword_score: float | None; fused_score: float

@dataclass(frozen=True)
class RetrievalResult:
    status: Literal["ok", "insufficient_evidence"]; hits: list[RetrievedChunk]
    degraded: list[str]; query_truncated: bool
    params: dict[str, float | int]           # k_v, k_k, rrf_k, limit, thresholds, boost
    knowledge_version: str                   # ingestion version + embedding model
```

### Knowledge graph (`app/knowledge/graph.py`, `GRAPH_SCHEMA_VERSION = "1"`)

- **Files are the source of truth (decision).** `graph_nodes`/`graph_edges` tables from the structure steering are deferred: the graph is small, reviewed as diffs in git, loaded in under a second at first use, and reproducible because Spec 07 records `graph_version`/`checksum` in each intelligence result. A later spec can mirror files into tables without changing the interface.
- Pydantic v2 models (`extra="forbid"`):
  - Node: `id` (`<type>:<slug>`), `type`, `label`, `aliases: list[str]` (English and Tamil), `domains: list[str]`, `description`.
  - Edge: `id` (`e-<nnn>`), `type`, `source`, `target`, `conditions: list[str]`, `explanation`, `verification_status`, `evidence` = `{source_id, chunk_id, page_start, page_end, section, excerpt}` for engineering edges, or `{kind: "department_seed", department_code}` for MANAGED_BY.
- Validation (raise `GraphValidationError` listing every problem): duplicate node or edge ids, unknown node references, unknown types, Source id not in `sources.json`, missing evidence on non-MANAGED_BY edges, unknown department code (seed: roads, water_supply, drainage, streetlights, electricity), excerpt empty or over 300 characters, more than 60 edges. Cycles are allowed.
- **Causal view.** Each causal edge is oriented cause → effect: MAY_CAUSE `u→v`; AFFECTS `u→v`; MAY_INDICATE (symptom `u` indicates mechanism `v`) as `v→u`; DEPENDS_ON (asset `u` depends on asset `v`) as `v→u`. REQUIRES, MANAGED_BY and MITIGATES are non-causal and appear only in `subgraph`.
- **Traversal.** Iterative DFS over the causal view (forward) or its reverse (backward), keeping a per-path visited set, depth bound (default 3, max `KNOWLEDGE_GRAPH_MAX_DEPTH` 5) and `max_paths` (default 50). A path is a node sequence; parallel edges between the same nodes are merged into one step listing all supporting edges, which deduplicates paths. Output sorted by length, then weakest verification status, then ids. `GraphPath(nodes, steps: list[PathStep(from, to, edges: list[EdgeRef])], weakest_status)` where `EdgeRef` carries id, type, conditions, explanation, verification_status, source_id, chunk_id, pages, excerpt.
- **Matching.** `match_nodes` normalizes text with `normalize_text`; English aliases match at word starts (as in `rules.keyword_categories`), Tamil aliases as substrings. Score = matched-alias characters / longest alias, `+0.1` when the node shares a requested domain; only `symptom` and `asset` nodes. Optional `use_embeddings=True` adds cosine similarity of node label embeddings (computed once, cached) with a 0.5 floor; off by default for determinism.
- `graph_version = f"{GRAPH_SCHEMA_VERSION}:{checksum[:16]}"`, `checksum = sha256(canonical JSON of both files, sorted keys)`.
- `background_rules = as_graph_edges()` kept separate, every edge `candidate_only: True`, never merged into engineering edges or paths.

### Curation and excerpt verification

- `scripts/curate_graph_edge.py --query TEXT [--domain D]` prints top chunks (id, source, pages, section, text); `--chunk-id ID --excerpt TEXT --type T --from N --to N` verifies the excerpt is in that chunk's text (whitespace-normalized, case-sensitive) and prints a draft edge JSON. Edges are authored by hand from that output; no edge is written without a verified excerpt.
- `scripts/verify_graph_excerpts.py` and its test check every engineering edge: the chunk exists, its `source_id` matches, pages match, and the excerpt is a substring. Backend: database (`CIVICSTEIN_LIVE_DB=1`) or deterministic re-chunking of local documents (same chunker, version and tokenizer give the same `chunk_id`). With neither available (CI without documents), the test is skipped with that reason; schema validation still runs.
- Curation scope (demo-driven): water main leak / burst, pipe joint failure, subgrade softening and erosion, pothole, pavement settlement, sinkhole / cavity collapse, drain blockage, waterlogging, flooding near electrical equipment, water ingress into luminaires and junction boxes, streetlight outage, plus inspection/repair actions and department ownership. Edges are kept only where an excerpt is found; status `source_supported` when the excerpt states the relationship, `curated_conditional` when it supports the relationship only under stated conditions.

### Settings (added to `app/core/config.py`)

`KNOWLEDGE_DIR` (default repo `knowledge/`), `KNOWLEDGE_VECTOR_K=12`, `KNOWLEDGE_KEYWORD_K=12`, `KNOWLEDGE_RRF_K=60`, `KNOWLEDGE_RESULT_LIMIT=6` (1–8), `KNOWLEDGE_MIN_VECTOR_SIMILARITY=0.35`, `KNOWLEDGE_MIN_KEYWORD_TERMS=2`, `KNOWLEDGE_DOMAIN_BOOST=1.2`, `KNOWLEDGE_CHUNK_TARGET_TOKENS=200`, `KNOWLEDGE_CHUNK_OVERLAP_TOKENS=35`, `KNOWLEDGE_CHUNK_MAX_TOKENS=254` (le 254), `KNOWLEDGE_MIN_CHARS_PER_PAGE=200`, `KNOWLEDGE_EMBED_BATCH=32`, `KNOWLEDGE_PAGE_LIMITS=""`, `KNOWLEDGE_GRAPH_MAX_DEPTH=5`. Placeholders added to `.env.example`.

## Data Models

Migration `0007` (revises `0006`) follows `0005`: `_ensure_extension("vector")` returns the actual schema; PostgreSQL-only DDL (vector retype, generated tsvector, GIN index) runs only when the dialect is PostgreSQL; SQLite tests use ORM `create_all`, where `embedding` is JSON and `search_tsv` is absent.

- `knowledge_documents`: id UUID PK; source_id varchar(80) unique; title text; publisher text null; url text null; year int null; domain varchar(32); sha256 char(64) null (of the stored chunks); file_size bigint null; licensing text null; redistributable bool default false; status varchar(16) check in (`pending`, `ingested`, `failed`); error_code varchar(48) null; page_count int null; pages_ingested int null; page_limit int null; chunk_count int default 0; ingestion_version varchar(48) null; embedding_model varchar(120) null; last_attempt_at, ingested_at timestamptz null; created_at, updated_at timestamptz.
- `knowledge_chunks`: id UUID PK; document_id FK cascade; chunk_id varchar(40) unique; ordinal int; unique (document_id, ordinal); section_path text null (` > ` joined); page_start, page_end int null with check `page_start IS NULL OR page_end IS NULL OR page_start <= page_end`; domain varchar(32) indexed; text text; text_sha256 char(64); token_count int check `token_count BETWEEN 1 AND 254`; embedding `<schema>.vector(384)` not null; embedding_model varchar(120); embedding_dims int check `= 384`; chunker_version varchar(16); `search_tsv tsvector GENERATED ALWAYS AS (setweight(to_tsvector('english'::regconfig, coalesce(section_path, '')), 'B') || setweight(to_tsvector('english'::regconfig, text), 'A')) STORED` with `ix_knowledge_chunks_search_tsv USING gin`; created_at.
- Downgrade drops both tables; the extension stays (as in `0005`).
- ORM: `KnowledgeDocument`, `KnowledgeChunk` in `app/knowledge/models.py`, imported where `Base.metadata` is assembled so SQLite tests create them.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Chunk token bound

For any section structure and text (including very long words, Tamil script, repeated whitespace and empty sections), every chunk's token count measured by the counter is between 1 and the token budget and equals the stored token_count.

**Validates: Requirements 3.1, 3.3, 3.4**

### Property 2: No text lost

For any input document, every non-whitespace word of the input appears in at least one chunk of the same section, and every chunk's page_start is at most page_end and within the input page range.

**Validates: Requirements 3.2, 3.4, 3.6**

### Property 3: Deterministic chunk identity

For any input document, chunking it twice yields identical sequences of chunk_id and text_sha256, and chunk_ids are unique within the document.

**Validates: Requirements 3.5**

### Property 4: Ingestion idempotence and replacement

For any sequence of ingest runs over small synthetic documents with edits between runs, after each run the stored chunks of each document are exactly the chunks of its current content, an unchanged document is reported `skipped` with its chunks unchanged, and no chunk of an earlier version remains.

**Validates: Requirements 4.2, 4.3**

### Property 5: RRF fusion correctness

For any two gated rankings, each fused score equals the sum of `1 / (60 + rank)` over the methods that contain the chunk (times the domain boost when applicable), results are sorted by fused score descending, at most `limit` results are returned, and improving a chunk's rank in one method never lowers its fused score.

**Validates: Requirements 5.1, 5.2**

### Property 6: Domain preference without exclusion

For any candidate set and domain list, a chunk outside the preferred domains that passes a gate remains eligible, and between two chunks with identical ranks the preferred-domain or cross_infrastructure chunk ranks at least as high.

**Validates: Requirements 5.4**

### Property 7: Thresholds and abstention

For any candidate set, every returned hit meets the vector gate or the keyword gate, and when no candidate meets either gate the result status is `insufficient_evidence` with zero hits.

**Validates: Requirements 5.5, 5.6**

### Property 8: Graph validation rejects invalid graphs

For any valid graph mutated by one defect (duplicate id, unknown node reference, unknown type, unknown Source id, missing evidence, unknown department code), loading raises a validation error naming the defect.

**Validates: Requirements 6.2, 6.3, 6.4**

### Property 9: Cycle-safe bounded traversal

For any graph, including graphs with cycles and parallel edges, and any start nodes and depth, traversal terminates, every returned path is simple, has at most depth edges, uses only existing edges and appears once; backward paths on the graph equal forward paths on the reversed causal view.

**Validates: Requirements 7.1, 7.2, 7.3, 7.4**

### Property 10: Graph files round trip and version stability

For any valid graph, serializing to canonical JSON and loading again gives an equal graph with the same graph_version, and reordering keys or list entries of nodes and edges does not change the checksum.

**Validates: Requirements 6.1, 7.6**

### Property 11: Alias matching

For any symptom or asset node and any surrounding text, text that contains one of the node's aliases as a word (English) or substring (Tamil) returns that node among the matches with the alias in matched_terms.

**Validates: Requirements 7.5**

## Error Handling

- Audit: never raises on a bad file; each problem is an issue in the report. Exit code 1 if any Source is `missing`, `checksum_mismatch`, `invalid` or `no_extractable_text`, else 0.
- Ingestion: per-document error codes as above; the run continues; exit code 1 when any document failed. Database unavailability aborts the run with `db_unavailable`.
- Retrieval: empty or whitespace query → `insufficient_evidence`; limit outside 1–8 → `ValueError`; embedder failure → keyword-only `degraded`; database errors propagate to the caller (Spec 07 decides the response).
- Graph: `GraphValidationError` at load; `get_knowledge_graph()` caches only successful loads; unknown node ids in traversal calls are ignored and listed in the result's `unknown_ids`.

## Testing Strategy

- **Property-based tests** with Hypothesis (pinned `6.122.3`), at least 100 examples each (`@settings(max_examples=100)`), one test per property, tagged `# Feature: 06-knowledge-rag-graph, Property N: <title>`. Chunking properties use the real tokenizer when its file is cached and the whitespace counter otherwise; Property 4 runs on in-memory SQLite with `FakeEmbedder`.
- **Unit tests**: PDF parsing on a tiny PDF generated in-test with `pypdf` (blank pages with text added through a minimal content stream) and on a fixture Markdown/HTML; heading detection; no-extractable-text failure; failed ingestion keeps old chunks; page limit recording; audit on a temp directory with a mismatched checksum, a missing file, an unlisted file, a duplicate and an HTML-in-PDF file; graph loader on the committed files; excerpt verification.
- **Live tests** (`CIVICSTEIN_LIVE_DB=1`, required): migration `0007` applied, a synthetic document ingested in a transaction that is rolled back or deleted in teardown, vector and full-text queries return the expected chunk, the generated tsvector and GIN index exist; excerpt verification of the committed graph against the ingested chunks.
- **Evaluation**: `evaluation/datasets/retrieval_v1.json` with about 30 queries written after ingestion from actual chunk text (relevant `source_id` and `chunk_id` labels, English and a few Tamil/romanized queries), plus about 8 unrelated queries (expect `insufficient_evidence`) and 4 prompt-injection queries (expect normal retrieval output only; the retriever never executes text). `scripts/evaluate_retrieval.py` reports Recall@5, Recall@6, MRR for vector-only, keyword-only and hybrid, and insufficient-evidence accuracy, from actual runs against the ingested database. Results and measured ingestion time, embedder init time, peak memory and any page limits go to `evaluation/results/retrieval_v1.json` and `docs/KIRO_USAGE.md`. Synthetic queries do not represent real-world accuracy.
- PBT does not apply to the audit script's file I/O or the live database checks; those use example and integration tests.
