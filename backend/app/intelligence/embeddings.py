"""Local text embeddings for complaint correlation (Spec 05, Requirement 1).

The model (ONNX all-MiniLM-L6-v2 through fastembed, 384 dimensions) loads lazily
on the first `embed()` call, never at import or startup, behind a lock so that
concurrent callers share one instance. Vectors are L2-normalized.

Text selection never modifies stored complaint text. English descriptions are
embedded directly. Tamil text uses the English transcript or, with AI consent,
an English translation from the configured text provider; otherwise the
embedding is recorded as missing. A missing embedding is a missing signal and
is never replaced by a fabricated vector.

Logs carry reason codes and complaint ids only, never complaint text.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import threading
import unicodedata
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.intelligence.providers import ProviderError
from app.modules.complaints.models import Complaint

logger = logging.getLogger(__name__)

EMBEDDING_DIMS = 384
TRANSLATION_KIND = "translation"
SOURCE_DESCRIPTION = "description"
SOURCE_TRANSCRIPT = "transcript_en"
SOURCE_TRANSLATION = "translation_en"

# Missing-signal reason codes (safe to log and to store in candidate evidence).
MISSING_NO_TEXT = "no_text"
MISSING_NO_CONSENT = "no_ai_consent_for_translation"
MISSING_TRANSLATION_UNAVAILABLE = "translation_unavailable"
MISSING_TRANSLATION_FAILED = "translation_failed"
MISSING_MODEL_UNAVAILABLE = "embedding_model_unavailable"

_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_SPACE = re.compile(r"\s+")


class EmbeddingUnavailable(Exception):
    """The embedding model could not be loaded or returned an invalid vector."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Embedder(Protocol):
    model_name: str
    dims: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


# ------------------------------------------------------------------ #
# Vectors
# ------------------------------------------------------------------ #

def l2_normalize(vector: Iterable[float]) -> list[float]:
    values = [float(v) for v in vector]
    if not all(math.isfinite(v) for v in values):
        raise EmbeddingUnavailable("non_finite_vector")
    norm = math.sqrt(sum(v * v for v in values))
    if norm == 0:
        raise EmbeddingUnavailable("zero_vector")
    return [v / norm for v in values]


def _checked(vectors: Iterable[Iterable[float]], dims: int, expected: int) -> list[list[float]]:
    out = [l2_normalize(v) for v in vectors]
    if len(out) != expected or any(len(v) != dims for v in out):
        raise EmbeddingUnavailable("dimension_mismatch")
    return out


class FakeEmbedder:
    """Deterministic feature-hashing embedder for tests (no model, no network).

    Each normalized word maps to a signed bucket, so texts that share words
    have a positive cosine similarity. It carries no semantic knowledge.
    """

    model_name = "fake-hash-384"
    dims = EMBEDDING_DIMS

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        vectors = []
        for value in texts:
            vector = [0.0] * self.dims
            tokens = normalize_text(value).split() or [value]
            for token in tokens:
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:4], "big") % self.dims
                vector[index] += 1.0 if digest[4] & 1 else -1.0
            if not any(vector):
                vector[0] = 1.0
            vectors.append(vector)
        return _checked(vectors, self.dims, len(texts))


class _LazyModelEmbedder:
    """Loads the model on first use under a lock; load failures are retried on the next call."""

    dims = EMBEDDING_DIMS

    def __init__(self, model_name: str, cache_dir: str | None) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir or None
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _load(self) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    def _encode(self, model: Any, texts: list[str]) -> Iterable[Iterable[float]]:  # pragma: no cover
        raise NotImplementedError

    def _get_model(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        self._model = self._load()
                    except Exception:
                        raise EmbeddingUnavailable("model_load_failed") from None
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._get_model()
        batch = list(texts)
        with self._lock:  # ONNX / torch sessions are used from one thread at a time
            try:
                vectors = list(self._encode(model, batch))
            except Exception:
                raise EmbeddingUnavailable("inference_failed") from None
        return _checked(vectors, self.dims, len(batch))


class FastEmbedEmbedder(_LazyModelEmbedder):
    def _load(self) -> Any:
        from fastembed import TextEmbedding  # imported lazily: keeps API startup memory low

        return TextEmbedding(model_name=self.model_name, cache_dir=self.cache_dir, threads=1)

    def _encode(self, model: Any, texts: list[str]) -> Iterable[Iterable[float]]:
        return model.embed(texts, batch_size=16)


class SentenceTransformersEmbedder(_LazyModelEmbedder):
    """Optional fallback; `sentence-transformers` is not a pinned dependency."""

    def _load(self) -> Any:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(self.model_name, cache_folder=self.cache_dir, device="cpu")

    def _encode(self, model: Any, texts: list[str]) -> Iterable[Iterable[float]]:
        return model.encode(texts, normalize_embeddings=True, convert_to_numpy=True).tolist()


_embedder: Embedder | None = None
_embedder_lock = threading.Lock()


def get_embedder() -> Embedder:
    """Return the process-wide embedder. Construction never loads the model."""
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            if _embedder is None:
                settings = get_settings()
                backend = settings.EMBEDDING_BACKEND
                if backend == "fake" and settings.APP_ENV == "production":
                    logger.warning("fake embedding backend ignored in production")
                    backend = "fastembed"
                if backend == "fake":
                    _embedder = FakeEmbedder()
                elif backend == "sentence-transformers":
                    _embedder = SentenceTransformersEmbedder(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR)
                else:
                    _embedder = FastEmbedEmbedder(settings.EMBEDDING_MODEL, settings.EMBEDDING_CACHE_DIR)
    return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    """Replace the embedder (tests). None resets to the configured backend on next use."""
    global _embedder
    with _embedder_lock:
        _embedder = embedder


# ------------------------------------------------------------------ #
# Text selection (pure)
# ------------------------------------------------------------------ #

def normalize_text(value: str) -> str:
    """NFC, strip URLs, lowercase and collapse whitespace. Returns a new string."""
    value = unicodedata.normalize("NFC", value or "")
    value = _URL.sub(" ", value)
    return _SPACE.sub(" ", value.lower()).strip()


def contains_tamil(value: str) -> bool:
    return bool(_TAMIL.search(value or ""))


def needs_english(complaint: Any) -> bool:
    """True when the description is Tamil (script or declared language), including romanized Tamil."""
    return getattr(complaint, "description_language", "") == "ta" or contains_tamil(complaint.description or "")


def _latest_ok(analyses: Iterable[Any], kind: str, max_version: int) -> dict[str, Any] | None:
    best = None
    for analysis in analyses:
        if analysis.kind == kind and analysis.status == "ok" and analysis.version <= max_version:
            if best is None or analysis.version > best.version:
                best = analysis
    return dict(best.result or {}) if best is not None else None


def _transcript_english(result: dict[str, Any] | None) -> str:
    if not result:
        return ""
    english = str(result.get("english_text") or "").strip()
    if english:
        return english
    original = str(result.get("original_text") or "").strip()
    if str(result.get("language", "")).lower() == "en" and not contains_tamil(original):
        return original
    return ""


def select_embedding_text(complaint: Any, analyses: Iterable[Any]) -> tuple[str, str] | None:
    """Choose normalized English text and its source, or None when no English text exists.

    `analyses` are the complaint's AIAnalysis rows; only `ok` results at or below
    the complaint's analysis version are used. The complaint is not modified.
    """
    analyses = list(analyses)
    version = int(getattr(complaint, "analysis_version", 1) or 1)
    spoken = _transcript_english(_latest_ok(analyses, "transcription", version))
    description = (complaint.description or "").strip()

    if description and not needs_english(complaint):
        combined = normalize_text(description + "\n" + spoken)
        return (combined, SOURCE_DESCRIPTION) if combined else None
    if spoken:
        normalized = normalize_text(spoken)
        if normalized:
            return normalized, SOURCE_TRANSCRIPT
    translation = _latest_ok(analyses, TRANSLATION_KIND, version)
    if translation:
        normalized = normalize_text(str(translation.get("english_text") or ""))
        if normalized and not contains_tamil(normalized):
            return normalized, SOURCE_TRANSLATION
    return None


def text_digest(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ #
# Persistence
# ------------------------------------------------------------------ #

@dataclass
class EmbeddingOutcome:
    embedding: ComplaintEmbedding | None
    missing_reason: str | None = None

    @property
    def missing(self) -> bool:
        return self.embedding is None


_VECTOR_TYPE = re.compile(r'^(?:(?:"[^"]+"|[a-z_][a-z0-9_$]*)\.)?vector\(384\)$')
_pg_vector_type: str | None = None


def _dialect(session: AsyncSession) -> str:
    return session.get_bind().dialect.name


async def _vector_type(session: AsyncSession) -> str:
    """Schema-qualified pgvector type of the column (Supabase installs it in `extensions`)."""
    global _pg_vector_type
    if _pg_vector_type is None:
        found = await session.scalar(text(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "WHERE a.attrelid = to_regclass('complaint_embeddings') AND a.attname = 'embedding'"
        ))
        if not found or not _VECTOR_TYPE.match(found):
            raise EmbeddingUnavailable("vector_column_missing")
        _pg_vector_type = found
    return _pg_vector_type


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(format(v, ".8g") for v in vector) + "]"


_PG_COLUMNS = (
    "SELECT id, complaint_id, analysis_version, model, dims, text_sha256, source, created_at, updated_at, "
    "embedding::text AS embedding FROM complaint_embeddings "
)


def _detached(row: Any) -> ComplaintEmbedding:
    # Detached object: PostgreSQL reads and writes the vector column through casts only.
    return ComplaintEmbedding(**{**row, "embedding": json.loads(row["embedding"])})


async def _load_version(session: AsyncSession, complaint_id: uuid.UUID, version: int) -> ComplaintEmbedding | None:
    """The complaint's embedding row for exactly this analysis version, if any."""
    if _dialect(session) != "postgresql":
        return await session.scalar(select(ComplaintEmbedding).where(
            ComplaintEmbedding.complaint_id == complaint_id, ComplaintEmbedding.analysis_version == version,
        ))
    row = (await session.execute(text(
        _PG_COLUMNS + "WHERE complaint_id = :cid AND analysis_version = :version"
    ), {"cid": complaint_id, "version": version})).mappings().first()
    return _detached(row) if row is not None else None


async def _load_reusable(session: AsyncSession, complaint_id: uuid.UUID, version: int, *, digest: str, model: str,
                         source: str, dims: int) -> ComplaintEmbedding | None:
    """Latest earlier-version row with identical text, model, source and dims (its vector can be copied)."""
    if _dialect(session) != "postgresql":
        return await session.scalar(select(ComplaintEmbedding).where(
            ComplaintEmbedding.complaint_id == complaint_id, ComplaintEmbedding.analysis_version < version,
            ComplaintEmbedding.text_sha256 == digest, ComplaintEmbedding.model == model,
            ComplaintEmbedding.source == source, ComplaintEmbedding.dims == dims,
        ).order_by(ComplaintEmbedding.analysis_version.desc()).limit(1))
    row = (await session.execute(text(
        _PG_COLUMNS + "WHERE complaint_id = :cid AND analysis_version < :version AND text_sha256 = :digest "
        "AND model = :model AND source = :source AND dims = :dims ORDER BY analysis_version DESC LIMIT 1"
    ), {"cid": complaint_id, "version": version, "digest": digest, "model": model, "source": source,
        "dims": dims})).mappings().first()
    return _detached(row) if row is not None else None


async def _upsert(session: AsyncSession, existing: ComplaintEmbedding | None, values: dict[str, Any]) -> ComplaintEmbedding:
    """Insert or refresh the row for (complaint_id, analysis_version); other versions are never touched.

    `existing` must be the row for the same (complaint_id, analysis_version), or None.
    """
    now = utcnow()
    if _dialect(session) != "postgresql":
        if existing is None:
            existing = ComplaintEmbedding(**values, created_at=now, updated_at=now)
            session.add(existing)
        else:
            for key, value in values.items():
                setattr(existing, key, value)
            existing.updated_at = now
        await session.flush()
        return existing

    vector_type = await _vector_type(session)
    params = {**values, "id": uuid.uuid4(), "now": now, "embedding": _vector_literal(values["embedding"])}
    row = (await session.execute(text(
        "INSERT INTO complaint_embeddings (id, complaint_id, analysis_version, model, dims, embedding, "
        "text_sha256, source, created_at, updated_at) VALUES (:id, :complaint_id, :analysis_version, :model, "
        f":dims, CAST(CAST(:embedding AS text) AS {vector_type}), :text_sha256, :source, :now, :now) "
        "ON CONFLICT (complaint_id, analysis_version) DO UPDATE SET "
        "model = EXCLUDED.model, dims = EXCLUDED.dims, embedding = EXCLUDED.embedding, "
        "text_sha256 = EXCLUDED.text_sha256, source = EXCLUDED.source, updated_at = EXCLUDED.updated_at "
        "RETURNING id, created_at"
    ), params)).mappings().one()
    return ComplaintEmbedding(**values, id=row["id"], created_at=row["created_at"], updated_at=now)


async def _translate(session: AsyncSession, complaint: Complaint, providers: Any) -> str | None:
    """Request and persist a consented English translation. Returns a missing reason or None."""
    if not complaint.ai_consent:
        return MISSING_NO_CONSENT
    translate = getattr(providers, "translate", None) if providers is not None else None
    if translate is None:
        return MISSING_TRANSLATION_UNAVAILABLE
    try:
        result = await translate(complaint.description)
    except ProviderError as exc:
        logger.info("embedding translation failed", extra={"complaint_id": str(complaint.id), "code": exc.code})
        return MISSING_TRANSLATION_FAILED
    settings = getattr(providers, "settings", None) or get_settings()
    session.add(AIAnalysis(
        complaint_id=complaint.id, kind=TRANSLATION_KIND, version=int(complaint.analysis_version or 1),
        status="ok", provider="groq", model=settings.GROQ_TEXT_MODEL, result=result.model_dump(mode="json"),
    ))
    await session.flush()
    return None


async def embed_complaint(session: AsyncSession, complaint: Complaint, *, embedder: Embedder | None = None,
                          providers: Any = None) -> EmbeddingOutcome:
    """Create or refresh the complaint's embedding, or report why it is missing.

    One row per (complaint, analysis_version); rows for earlier versions are
    kept unchanged. Idempotent: rerunning at the same version with the same
    text, model and source returns the existing row. When an earlier version
    embedded the same text, its vector is copied instead of re-embedding.
    Flushes but never commits; the caller owns the transaction.
    """
    embedder = embedder or get_embedder()
    analyses = list(await session.scalars(select(AIAnalysis).where(
        AIAnalysis.complaint_id == complaint.id,
        AIAnalysis.kind.in_(("transcription", TRANSLATION_KIND)),
        AIAnalysis.status == "ok",
    )))
    selection = select_embedding_text(complaint, analyses)
    if selection is None and needs_english(complaint) and (complaint.description or "").strip():
        reason = await _translate(session, complaint, providers)
        if reason is not None:
            logger.info("embedding missing", extra={"complaint_id": str(complaint.id), "code": reason})
            return EmbeddingOutcome(None, reason)
        analyses = list(await session.scalars(select(AIAnalysis).where(
            AIAnalysis.complaint_id == complaint.id, AIAnalysis.kind == TRANSLATION_KIND, AIAnalysis.status == "ok",
        )))
        selection = select_embedding_text(complaint, analyses)
    if selection is None:
        logger.info("embedding missing", extra={"complaint_id": str(complaint.id), "code": MISSING_NO_TEXT})
        return EmbeddingOutcome(None, MISSING_NO_TEXT)

    normalized, source = selection
    digest = text_digest(normalized)
    version = int(complaint.analysis_version or 1)
    existing = await _load_version(session, complaint.id, version)
    values: dict[str, Any] = {
        "complaint_id": complaint.id, "analysis_version": version, "model": embedder.model_name,
        "dims": embedder.dims, "text_sha256": digest, "source": source,
    }
    if (existing is not None and existing.text_sha256 == digest and existing.model == embedder.model_name
            and existing.source == source and existing.dims == embedder.dims):
        return EmbeddingOutcome(existing)  # idempotent re-run at the same version
    earlier = await _load_reusable(session, complaint.id, version, digest=digest, model=embedder.model_name,
                                   source=source, dims=embedder.dims)
    if earlier is not None:
        # Same text, model and source as an earlier version: copy the vector into
        # a new row for this version; the earlier row is left unchanged.
        values["embedding"] = list(earlier.embedding)
        return EmbeddingOutcome(await _upsert(session, existing, values))

    try:
        (vector,) = await asyncio.to_thread(embedder.embed, [normalized])
        if len(vector) != EMBEDDING_DIMS:
            raise EmbeddingUnavailable("dimension_mismatch")
    except EmbeddingUnavailable as exc:
        logger.warning("embedding model unavailable", extra={"complaint_id": str(complaint.id), "code": exc.code})
        return EmbeddingOutcome(None, MISSING_MODEL_UNAVAILABLE)
    except Exception:
        logger.warning("embedding model unavailable", extra={"complaint_id": str(complaint.id), "code": "unexpected"})
        return EmbeddingOutcome(None, MISSING_MODEL_UNAVAILABLE)
    values["embedding"] = vector
    return EmbeddingOutcome(await _upsert(session, existing, values))


async def ensure_complaint_embedding(session: AsyncSession, complaint: Complaint, *, embedder: Embedder | None = None,
                                     providers: Any = None) -> ComplaintEmbedding | None:
    """Convenience wrapper: the embedding, or None when the semantic signal is missing."""
    return (await embed_complaint(session, complaint, embedder=embedder, providers=providers)).embedding
