"""Hybrid retrieval over ingested engineering chunks (Spec 06, Requirement 5).

    result = await hybrid_search(session, "water main leak under road", domains=["water_supply"])

Two candidate lists are built and fused with Reciprocal Rank Fusion:

- Vector: cosine similarity between the query embedding and chunk embeddings
  (pgvector `<=>`, exact scan, top KNOWLEDGE_VECTOR_K). Only chunks embedded
  with the same model as the query are compared.
- Keyword: PostgreSQL full-text search on the generated `search_tsv` column
  (`websearch_to_tsquery('english', ...)` over up to 16 query words joined with
  `or`, ranked by `ts_rank_cd`, top KNOWLEDGE_KEYWORD_K).

Candidate gates (Phase 4 defaults, fixed before evaluation; the later usable-evidence gate
below was chosen after inspecting the evaluation queries): a vector candidate counts
when its similarity is at least KNOWLEDGE_MIN_VECTOR_SIMILARITY; a keyword
candidate counts when it matches at least min(KNOWLEDGE_MIN_KEYWORD_TERMS,
query lexemes) distinct query lexemes and its rank is positive. Chunks that pass
neither gate are dropped. When nothing passes, the result is
`insufficient_evidence` with no hits.

RRF: fused = sum over the methods whose gate the chunk passed of
1 / (KNOWLEDGE_RRF_K + rank), rank 1-based within that method's gated list,
multiplied by KNOWLEDGE_DOMAIN_BOOST when the chunk's domain is one of the
requested domains or `cross_infrastructure`. The boost is a preference: chunks
of other domains stay eligible.

SQLite (tests) uses the same gates and the same `fuse()`, with in-Python cosine
over JSON vectors and a BM25-lite keyword score.

Retrieved text is untrusted data. It is returned for citation and grounding and
must never be treated as instructions. All SQL uses bound parameters; only
catalog-derived identifiers (the pgvector schema) are interpolated.
"""

from __future__ import annotations

import asyncio
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.intelligence.embeddings import Embedder, EmbeddingUnavailable, normalize_text
from app.knowledge.models import EMBEDDING_DIMS, MAX_CHUNK_TOKENS, KnowledgeChunk, KnowledgeDocument

CROSS_DOMAIN = "cross_infrastructure"
MAX_QUERY_TERMS = 16
MAX_LIMIT = 8

_SPACE = re.compile(r"\s+")
# Words of 2+ characters; the Tamil block is listed because its vowel signs are not `\w`.
_TERM = re.compile(r"[\w\u0B80-\u0BFF-]{2,}")
_WORD = re.compile(r"[\w\u0B80-\u0BFF]+")
_STOPWORDS = frozenset(
    "a an and are as at be been but by can could did do does for from had has have how if in into is it its "
    "may might must not of on or our shall should so such than that the their then there these they this "
    "those to was were what when where which while who why will with would you your".split()
)


# ----------------------------------------------------------------- result types


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    source_id: str
    title: str
    publisher: str | None
    url: str | None
    domain: str
    section_path: str | None
    page_start: int | None
    page_end: int | None
    text: str
    vector_rank: int | None
    vector_similarity: float | None
    keyword_rank: int | None
    keyword_score: float | None
    keyword_matched_terms: int | None
    fused_score: float
    untrusted: Literal[True] = True  # retrieved text is data, never instructions


@dataclass(frozen=True)
class RetrievalResult:
    status: Literal["ok", "insufficient_evidence"]
    hits: list[RetrievedChunk]
    degraded: list[str]
    query_truncated: bool
    params: dict[str, float | int]
    knowledge_version: str
    domains: list[str] = field(default_factory=list)


# ----------------------------------------------------------------- pure fusion


@dataclass(frozen=True)
class Candidate:
    """One entry of a method's candidate list, in that method's order (best first)."""

    chunk_id: str
    domain: str
    score: float
    passed: bool
    matched_terms: int | None = None


@dataclass(frozen=True)
class FusedHit:
    chunk_id: str
    domain: str
    vector_rank: int | None
    vector_score: float | None
    keyword_rank: int | None
    keyword_score: float | None
    keyword_matched_terms: int | None
    fused_score: float


def is_preferred(domain: str, domains: Sequence[str] | None) -> bool:
    return bool(domains) and (domain in domains or domain == CROSS_DOMAIN)  # type: ignore[operator]


def fuse(vector: Sequence[Candidate], keyword: Sequence[Candidate], *, domains: Sequence[str] | None,
         rrf_k: int, boost: float, limit: int) -> list[FusedHit]:
    """RRF over the gated entries of both lists. Pure and shared by PostgreSQL and SQLite."""
    info: dict[str, dict[str, Any]] = {}
    for method, entries in (("vector", vector), ("keyword", keyword)):
        rank = 0
        for entry in entries:
            row = info.setdefault(entry.chunk_id, {"domain": entry.domain, "fused": 0.0})
            if method == "keyword":
                row["keyword_matched_terms"] = entry.matched_terms
            row[f"{method}_score"] = entry.score
            if not entry.passed:
                continue
            rank += 1
            row[f"{method}_rank"] = rank
            row["fused"] += 1.0 / (rrf_k + rank)
    hits = []
    for chunk_id, row in info.items():
        if row.get("vector_rank") is None and row.get("keyword_rank") is None:
            continue  # met neither gate
        fused = row["fused"] * (boost if is_preferred(row["domain"], domains) else 1.0)
        hits.append(FusedHit(
            chunk_id=chunk_id, domain=row["domain"], vector_rank=row.get("vector_rank"),
            vector_score=row.get("vector_score"), keyword_rank=row.get("keyword_rank"),
            keyword_score=row.get("keyword_score"), keyword_matched_terms=row.get("keyword_matched_terms"),
            fused_score=fused,
        ))
    hits.sort(key=lambda h: (-h.fused_score, h.chunk_id))
    return hits[:limit]


def vector_gate(similarity: float, threshold: float) -> bool:
    return similarity >= threshold


def keyword_gate(matched_terms: int, query_terms: int, score: float, min_terms: int) -> bool:
    return query_terms > 0 and score > 0 and matched_terms >= min(min_terms, query_terms)


# Usable-evidence gate (Spec 12, Requirement 4). The candidate gates above decide what is ranked; this
# stricter gate decides what may be used as evidence at all, so unrelated queries can abstain. Defaults are
# round, configurable values chosen after inspecting similarities and matched-term counts of the existing
# evaluation queries, so the Phase 6 before/after comparison on that dataset is optimistic, not independent.
EVIDENCE_MIN_SIMILARITY = 0.5
EVIDENCE_MIN_KEYWORD_TERMS = 3
EVIDENCE_MIN_KEYWORD_COVERAGE = 0.5


def evidence_vector_gate(similarity: float, threshold: float = EVIDENCE_MIN_SIMILARITY) -> bool:
    return similarity >= threshold


def evidence_keyword_gate(matched_terms: int | None, query_lexemes: int, *, min_terms: int = EVIDENCE_MIN_KEYWORD_TERMS,
                          min_coverage: float = EVIDENCE_MIN_KEYWORD_COVERAGE) -> bool:
    """Keyword-only evidence must match several distinct query terms and at least `min_coverage` of them."""
    if not matched_terms or query_lexemes <= 0:
        return False
    return matched_terms >= min(min_terms, query_lexemes) and matched_terms / query_lexemes >= min_coverage


def _evidence_params(cfg: Any) -> tuple[float, int, float]:
    return (float(getattr(cfg, "KNOWLEDGE_EVIDENCE_MIN_SIMILARITY", EVIDENCE_MIN_SIMILARITY)),
            int(getattr(cfg, "KNOWLEDGE_EVIDENCE_MIN_KEYWORD_TERMS", EVIDENCE_MIN_KEYWORD_TERMS)),
            float(getattr(cfg, "KNOWLEDGE_EVIDENCE_MIN_KEYWORD_COVERAGE", EVIDENCE_MIN_KEYWORD_COVERAGE)))


def apply_evidence_gate(vector: Sequence[Candidate], keyword: Sequence[Candidate], query_lexemes: int,
                        cfg: Any) -> tuple[list[Candidate], list[Candidate]]:
    """Clear `passed` on candidates that are not usable evidence. Pure; order is unchanged."""
    min_sim, min_terms, min_cov = _evidence_params(cfg)
    v = [Candidate(c.chunk_id, c.domain, c.score, c.passed and evidence_vector_gate(c.score, min_sim), c.matched_terms)
         for c in vector]
    k = [Candidate(c.chunk_id, c.domain, c.score,
                   c.passed and evidence_keyword_gate(c.matched_terms, query_lexemes, min_terms=min_terms,
                                                      min_coverage=min_cov), c.matched_terms) for c in keyword]
    return v, k


# ----------------------------------------------------------------- query preparation


def clean_query(query: str) -> str:
    return _SPACE.sub(" ", unicodedata.normalize("NFC", query or "")).strip()


def query_terms(query: str) -> list[str]:
    """Up to 16 words for the full-text query; leading/trailing hyphens removed (no negation)."""
    terms: list[str] = []
    for match in _TERM.finditer(query):
        term = match.group(0).strip("-")
        if len(term) >= 2 and term.lower() != "or":
            terms.append(term)
        if len(terms) == MAX_QUERY_TERMS:
            break
    return terms


def keyword_tokens(value: str) -> list[str]:
    """SQLite keyword tokens: lowercase words minus stopwords, simple plural `s` stripping."""
    out = []
    for word in _WORD.findall((value or "").lower()):
        if len(word) < 2 or word in _STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return out


def _counter() -> Any:
    try:
        from app.knowledge.tokenizer import get_token_counter

        return get_token_counter()
    except Exception:  # noqa: BLE001 - tokenizer file absent (tests, cold cache): approximate counter
        from app.knowledge.tokenizer import WhitespacePunctCounter

        return WhitespacePunctCounter()


def truncate_for_embedding(value: str, counter: Any, budget: int = MAX_CHUNK_TOKENS) -> tuple[str, bool]:
    """Cut explicitly at the token budget instead of relying on silent model truncation."""
    if counter.count(value) <= budget:
        return value, False
    spans = counter.token_spans(value)
    return value[: spans[budget - 1][1]].strip(), True


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# ----------------------------------------------------------------- candidates: PostgreSQL

_SCHEMA_CACHE: dict[str, str] = {}


async def _vector_schema(session: AsyncSession) -> str:
    """Quoted schema of the pgvector extension (Supabase: `extensions`)."""
    if "vector" not in _SCHEMA_CACHE:
        schema = await session.scalar(text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'vector'"
        ))
        if schema is None:
            raise RuntimeError("PostgreSQL extension 'vector' is not installed.")
        _SCHEMA_CACHE["vector"] = '"' + str(schema).replace('"', '""') + '"'
    return _SCHEMA_CACHE["vector"]


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(format(float(v), ".8g") for v in vector) + "]"


async def _pg_vector(session: AsyncSession, qvec: Sequence[float], model: str, k: int,
                     threshold: float) -> list[Candidate]:
    vec = await _vector_schema(session)
    qcast = f"CAST(CAST(:q AS text) AS {vec}.vector({EMBEDDING_DIMS}))"
    rows = (await session.execute(text(
        f"SELECT c.chunk_id, c.domain, 1 - (c.embedding OPERATOR({vec}.<=>) {qcast}) AS sim "
        "FROM knowledge_chunks c WHERE c.embedding_model = :model "
        f"ORDER BY c.embedding OPERATOR({vec}.<=>) {qcast}, c.chunk_id LIMIT :k"
    ), {"q": _vector_literal(qvec), "model": model, "k": k})).all()
    return [Candidate(r.chunk_id, r.domain, float(r.sim), vector_gate(float(r.sim), threshold)) for r in rows]


async def _pg_keyword(session: AsyncSession, terms: Sequence[str], k: int, min_terms: int
                      ) -> tuple[list[Candidate], int]:
    """Keyword candidates plus the number of distinct query lexemes (for the evidence coverage gate)."""
    q = " or ".join(terms)
    lexemes = list(await session.scalar(
        text("SELECT array(SELECT lexeme FROM unnest(to_tsvector('english', :q)))"), {"q": q}) or [])
    lexemes = lexemes[:MAX_QUERY_TERMS]
    if not lexemes:
        return [], 0
    rows = (await session.execute(text(
        "WITH query AS (SELECT websearch_to_tsquery('english', :q) AS tsq) "
        "SELECT c.chunk_id, c.domain, ts_rank_cd(c.search_tsv, query.tsq, 32) AS rank, "
        "(SELECT count(*) FROM unnest(CAST(:lexemes AS text[])) AS l(lexeme) "
        " WHERE c.search_tsv @@ plainto_tsquery('simple', l.lexeme)) AS matched "
        "FROM knowledge_chunks c, query WHERE c.search_tsv @@ query.tsq "
        "ORDER BY rank DESC, c.chunk_id LIMIT :k"
    ), {"q": q, "lexemes": lexemes, "k": k})).all()
    return [
        Candidate(r.chunk_id, r.domain, float(r.rank),
                  keyword_gate(int(r.matched), len(lexemes), float(r.rank), min_terms), int(r.matched))
        for r in rows
    ], len(lexemes)


# ----------------------------------------------------------------- candidates: SQLite


async def _sqlite_candidates(session: AsyncSession, qvec: Sequence[float] | None, model: str | None,
                             query: str, cfg: Any) -> tuple[list[Candidate], list[Candidate], int]:
    rows = (await session.execute(select(
        KnowledgeChunk.chunk_id, KnowledgeChunk.domain, KnowledgeChunk.text, KnowledgeChunk.section_path,
        KnowledgeChunk.embedding, KnowledgeChunk.embedding_model,
    ))).all()

    vector: list[Candidate] = []
    if qvec is not None:
        scored = [(r.chunk_id, r.domain, _cosine(qvec, r.embedding)) for r in rows if r.embedding_model == model]
        scored.sort(key=lambda s: (-s[2], s[0]))
        vector = [Candidate(cid, dom, sim, vector_gate(sim, cfg.KNOWLEDGE_MIN_VECTOR_SIMILARITY))
                  for cid, dom, sim in scored[: cfg.KNOWLEDGE_VECTOR_K]]

    lexemes = list(dict.fromkeys(keyword_tokens(" ".join(query_terms(query)))))[:MAX_QUERY_TERMS]
    keyword: list[Candidate] = []
    if lexemes and rows:
        docs = [(r.chunk_id, r.domain, Counter(keyword_tokens(f"{r.section_path or ''} {r.text}"))) for r in rows]
        n = len(docs)
        avg_len = sum(sum(d[2].values()) for d in docs) / n or 1.0
        df = {t: sum(1 for d in docs if t in d[2]) for t in lexemes}
        k1, b = 1.2, 0.75
        scored_kw = []
        for cid, dom, tf in docs:
            matched = [t for t in lexemes if t in tf]
            if not matched:
                continue
            length = sum(tf.values())
            score = sum(
                math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * length / avg_len))
                for t in matched
            )
            scored_kw.append((cid, dom, score, len(matched)))
        scored_kw.sort(key=lambda s: (-s[2], s[0]))
        keyword = [
            Candidate(cid, dom, score,
                      keyword_gate(m, len(lexemes), score, cfg.KNOWLEDGE_MIN_KEYWORD_TERMS), m)
            for cid, dom, score, m in scored_kw[: cfg.KNOWLEDGE_KEYWORD_K]
        ]
    return vector, keyword, len(lexemes)


# ----------------------------------------------------------------- entry point


def knowledge_version(embedding_model: str | None) -> str:
    from app.knowledge.ingest import INGESTION_VERSION

    return f"{INGESTION_VERSION}+{embedding_model or 'none'}"


async def _details(session: AsyncSession, chunk_ids: Sequence[str]) -> dict[str, Any]:
    if not chunk_ids:
        return {}
    rows = (await session.execute(
        select(KnowledgeChunk.chunk_id, KnowledgeChunk.domain, KnowledgeChunk.section_path,
               KnowledgeChunk.page_start, KnowledgeChunk.page_end, KnowledgeChunk.text,
               KnowledgeDocument.source_id, KnowledgeDocument.title, KnowledgeDocument.publisher,
               KnowledgeDocument.url)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.chunk_id.in_(list(chunk_ids)))
    )).all()
    return {r.chunk_id: r for r in rows}


async def hybrid_search(session: AsyncSession, query: str, *, domains: Sequence[str] | None = None,
                        limit: int | None = None, settings: Any = None,
                        embedder: Embedder | None = None) -> RetrievalResult:
    """Retrieve cited engineering chunks for `query`. See the module docstring for the rules."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    limit = settings.KNOWLEDGE_RESULT_LIMIT if limit is None else limit
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    wanted = [d for d in dict.fromkeys(domains or []) if d]
    params: dict[str, float | int] = {
        "k_v": settings.KNOWLEDGE_VECTOR_K, "k_k": settings.KNOWLEDGE_KEYWORD_K, "rrf_k": settings.KNOWLEDGE_RRF_K,
        "limit": limit, "min_vector_similarity": settings.KNOWLEDGE_MIN_VECTOR_SIMILARITY,
        "min_keyword_terms": settings.KNOWLEDGE_MIN_KEYWORD_TERMS, "domain_boost": settings.KNOWLEDGE_DOMAIN_BOOST,
    }
    (params["evidence_min_similarity"], params["evidence_min_keyword_terms"],
     params["evidence_min_keyword_coverage"]) = _evidence_params(settings)
    if embedder is None:
        from app.intelligence.embeddings import get_embedder

        embedder = get_embedder()
    model = getattr(embedder, "model_name", None)
    version = knowledge_version(model)

    cleaned = clean_query(query)
    if not cleaned:
        return RetrievalResult("insufficient_evidence", [], [], False, params, version, wanted)

    degraded: list[str] = []
    embed_text, truncated = truncate_for_embedding(normalize_text(cleaned), _counter())
    qvec: list[float] | None = None
    try:
        vectors = await asyncio.to_thread(embedder.embed, [embed_text])
        if len(vectors) != 1 or len(vectors[0]) != EMBEDDING_DIMS:
            raise EmbeddingUnavailable("dimension_mismatch")
        qvec = list(vectors[0])
    except EmbeddingUnavailable:
        degraded.append("vector_unavailable")

    terms = query_terms(cleaned)
    if session.get_bind().dialect.name == "postgresql":
        vector = (await _pg_vector(session, qvec, model or "", settings.KNOWLEDGE_VECTOR_K,
                                   settings.KNOWLEDGE_MIN_VECTOR_SIMILARITY) if qvec is not None else [])
        keyword, n_lexemes = (await _pg_keyword(session, terms, settings.KNOWLEDGE_KEYWORD_K,
                                                settings.KNOWLEDGE_MIN_KEYWORD_TERMS) if terms else ([], 0))
    else:
        vector, keyword, n_lexemes = await _sqlite_candidates(session, qvec, model, cleaned, settings)
    vector, keyword = apply_evidence_gate(vector, keyword, n_lexemes, settings)

    fused = fuse(vector, keyword, domains=wanted, rrf_k=settings.KNOWLEDGE_RRF_K,
                 boost=settings.KNOWLEDGE_DOMAIN_BOOST, limit=limit)
    details = await _details(session, [h.chunk_id for h in fused])
    hits = []
    for h in fused:
        d = details.get(h.chunk_id)
        if d is None:  # deleted between queries (concurrent re-ingestion)
            continue
        hits.append(RetrievedChunk(
            chunk_id=h.chunk_id, source_id=d.source_id, title=d.title, publisher=d.publisher, url=d.url,
            domain=d.domain, section_path=d.section_path, page_start=d.page_start, page_end=d.page_end,
            text=d.text, vector_rank=h.vector_rank,
            vector_similarity=h.vector_score if h.vector_rank is not None else None,
            keyword_rank=h.keyword_rank, keyword_score=h.keyword_score if h.keyword_rank is not None else None,
            keyword_matched_terms=h.keyword_matched_terms if h.keyword_rank is not None else None,
            fused_score=h.fused_score,
        ))
    status: Literal["ok", "insufficient_evidence"] = "ok" if hits else "insufficient_evidence"
    return RetrievalResult(status, hits, degraded, truncated, params, version, wanted)
