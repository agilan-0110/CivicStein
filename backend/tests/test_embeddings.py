"""Local embeddings, versioning, Tamil handling and missing signals (Spec 05, Requirements 1.2-1.6).

All data is synthetic. The suite uses the deterministic FakeEmbedder; the real
ONNX model runs only with CIVICSTEIN_REAL_EMBEDDINGS=1.
"""

from __future__ import annotations

import logging
import math
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings as hsettings, strategies as st
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.intelligence import embeddings as emb
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.intelligence.providers import ProviderError
from app.intelligence.schemas import TranslationResult
from app.modules.complaints.models import Complaint

BACKEND = Path(__file__).resolve().parent.parent
TAMIL = "சாலையில் குழாய் உடைந்து தண்ணீர் வீணாகிறது"


def _complaint(description: str = "", language: str = "en", version: int = 1):
    return SimpleNamespace(description=description, description_language=language, analysis_version=version)


def _analysis(kind: str, result: dict, *, status: str = "ok", version: int = 1):
    return SimpleNamespace(kind=kind, status=status, version=version, result=result)


def _norm(vector) -> float:
    return math.sqrt(sum(v * v for v in vector))


# ------------------------------------------------------------------ #
# Text selection and normalization (pure)
# ------------------------------------------------------------------ #

def test_english_description_is_used_and_original_untouched():
    original = "  Water LEAKING near   the bus stop\u00a0see https://example.org/x  "
    complaint = _complaint(original)
    assert emb.select_embedding_text(complaint, []) == ("water leaking near the bus stop see", "description")
    assert complaint.description == original


def test_english_description_includes_english_transcript():
    analyses = [_analysis("transcription", {"original_text": "pipe burst", "language": "en"})]
    assert emb.select_embedding_text(_complaint("Road flooded."), analyses) == ("road flooded. pipe burst", "description")


def test_tamil_uses_transcript_english_text():
    analyses = [_analysis("transcription", {"original_text": TAMIL, "language": "ta",
                                            "english_text": "The pipe is broken and water is flowing."})]
    complaint = _complaint(TAMIL, "ta")
    assert emb.select_embedding_text(complaint, analyses) == (
        "the pipe is broken and water is flowing.", "transcript_en")
    assert complaint.description == TAMIL


def test_tamil_without_english_is_missing():
    analyses = [_analysis("transcription", {"original_text": TAMIL, "language": "ta", "english_text": None}),
                _analysis("transcription", {"original_text": "x", "language": "en", "english_text": "Leak."},
                          status="failed", version=1)]
    assert emb.select_embedding_text(_complaint(TAMIL, "auto"), analyses) is None
    # Romanized Tamil declared as Tamil also needs an English version.
    assert emb.select_embedding_text(_complaint("kuzhaai udaindhu", "ta"), []) is None
    assert emb.select_embedding_text(_complaint("   "), []) is None


def test_translation_used_and_future_versions_ignored():
    analyses = [_analysis("translation", {"english_text": "Broken pipe on the road."}),
                _analysis("translation", {"english_text": "Later version."}, version=2)]
    assert emb.select_embedding_text(_complaint(TAMIL, "ta", version=1), analyses) == (
        "broken pipe on the road.", "translation_en")
    assert emb.select_embedding_text(_complaint(TAMIL, "ta", version=2), analyses)[0] == "later version."


def test_normalize_text_applies_nfc():
    decomposed = "cafe\u0301"
    assert emb.normalize_text(decomposed) == "caf\u00e9"


# ------------------------------------------------------------------ #
# Fake embedder
# ------------------------------------------------------------------ #

@hsettings(max_examples=60, deadline=None)
@given(st.text(max_size=200))
def test_fake_embedder_is_384d_normalized_and_deterministic(value):
    first, second = emb.FakeEmbedder().embed([value, value])
    assert len(first) == emb.EMBEDDING_DIMS
    assert math.isclose(_norm(first), 1.0, rel_tol=1e-9)
    assert first == second == emb.FakeEmbedder().embed([value])[0]


def test_fake_embedder_shares_signal_for_shared_words():
    a, b, c = emb.FakeEmbedder().embed(["water pipe leak road", "water pipe leak", "streetlight dark"])
    dot = lambda x, y: sum(i * j for i, j in zip(x, y))  # noqa: E731
    assert dot(a, b) > dot(a, c)


def test_l2_normalize_rejects_invalid_vectors():
    with pytest.raises(emb.EmbeddingUnavailable):
        emb.l2_normalize([0.0, 0.0])
    with pytest.raises(emb.EmbeddingUnavailable):
        emb.l2_normalize([float("nan"), 1.0])


# ------------------------------------------------------------------ #
# Lazy loading
# ------------------------------------------------------------------ #

def test_module_import_and_construction_do_not_load_model():
    code = (
        "import sys\n"
        "from app.intelligence import embeddings as e\n"
        "x = e.FastEmbedEmbedder('sentence-transformers/all-MiniLM-L6-v2', None)\n"
        "assert not x.loaded\n"
        "assert 'fastembed' not in sys.modules and 'onnxruntime' not in sys.modules\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


def test_get_embedder_uses_configured_fake_backend_in_tests():
    emb.set_embedder(None)
    try:
        assert isinstance(emb.get_embedder(), emb.FakeEmbedder)
        assert emb.get_embedder() is emb.get_embedder()
    finally:
        emb.set_embedder(None)


class _BrokenModel(emb.FastEmbedEmbedder):
    loads = 0

    def _load(self):
        type(self).loads += 1
        raise OSError("synthetic download failure")


def test_model_load_failure_raises_unavailable_and_retries_later():
    broken = _BrokenModel("m", None)
    for _ in range(2):
        with pytest.raises(emb.EmbeddingUnavailable) as info:
            broken.embed(["text"])
        assert info.value.code == "model_load_failed"
    assert _BrokenModel.loads == 2 and not broken.loaded


# ------------------------------------------------------------------ #
# Persistence on SQLite
# ------------------------------------------------------------------ #

async def _store(session, **fields) -> Complaint:
    complaint = Complaint(reference=f"CS-2026-EMB{os.urandom(3).hex().upper()}", submission_type="citizen", **fields)
    session.add(complaint)
    await session.flush()
    return complaint


async def _count(session) -> int:
    return await session.scalar(select(func.count()).select_from(ComplaintEmbedding))


async def _rows(session, complaint_id) -> list[ComplaintEmbedding]:
    return list(await session.scalars(select(ComplaintEmbedding).where(
        ComplaintEmbedding.complaint_id == complaint_id).order_by(ComplaintEmbedding.analysis_version)))


async def test_upsert_is_idempotent_within_a_version(auth_db):
    fake = emb.FakeEmbedder()
    async with auth_db() as session:
        complaint = await _store(session, description="Water leaking from a pipe near the bus stop.")
        first = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        again = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        assert first is not None and again.id == first.id and fake.calls == 1 and await _count(session) == 1
        assert (first.dims, first.source, first.model, first.analysis_version) == (384, "description", "fake-hash-384", 1)
        assert first.text_sha256 == emb.text_digest("water leaking from a pipe near the bus stop.")


async def test_reprocess_creates_a_new_version_row_and_keeps_the_old_one(auth_db):
    fake = emb.FakeEmbedder()
    async with auth_db() as session:
        complaint = await _store(session, description="Water leaking from a pipe near the bus stop.")
        v1 = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        v1_vector = list(v1.embedding)

        complaint.analysis_version = 2  # reprocessed, same text: vector copied, no re-embedding
        v2 = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        assert v2.id != v1.id and v2.analysis_version == 2 and fake.calls == 1
        assert v2.embedding == v1_vector and v2.text_sha256 == v1.text_sha256
        rerun = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        assert rerun.id == v2.id and await _count(session) == 2  # idempotent: no duplicate v2

        session.add(AIAnalysis(complaint_id=complaint.id, kind="transcription", version=2, status="ok",
                               result={"original_text": "Also a pothole.", "language": "en"}))
        await session.flush()
        changed = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        assert changed.id == v2.id and fake.calls == 2  # same version, new text: v2 refreshed in place

        rows = await _rows(session, complaint.id)
        assert [r.analysis_version for r in rows] == [1, 2]
        assert rows[0].embedding == v1_vector  # v1 untouched
        assert rows[0].text_sha256 == emb.text_digest("water leaking from a pipe near the bus stop.")
        assert rows[1].text_sha256 != rows[0].text_sha256
        assert complaint.description == "Water leaking from a pipe near the bus stop."


async def test_duplicate_version_row_is_rejected_by_the_composite_key(auth_db):
    fake = emb.FakeEmbedder()
    async with auth_db() as session:
        complaint = await _store(session, description="Streetlight out on the corner.")
        row = await emb.ensure_complaint_embedding(session, complaint, embedder=fake)
        session.add(ComplaintEmbedding(complaint_id=complaint.id, analysis_version=1, model=row.model, dims=384,
                                       embedding=list(row.embedding), text_sha256=row.text_sha256, source="description"))
        with pytest.raises(IntegrityError):
            await session.flush()


class _Translator:
    def __init__(self, outcome) -> None:
        self.outcome = outcome
        self.calls = 0

    async def translate(self, citizen_text):
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


async def test_tamil_translation_requires_consent_and_is_persisted_once(auth_db):
    fake = emb.FakeEmbedder()
    translator = _Translator(TranslationResult(english_text="The pipe on the road is broken."))
    async with auth_db() as session:
        no_consent = await _store(session, description=TAMIL, description_language="ta", ai_consent=False)
        outcome = await emb.embed_complaint(session, no_consent, embedder=fake, providers=translator)
        assert outcome.missing and outcome.missing_reason == emb.MISSING_NO_CONSENT and translator.calls == 0

        consented = await _store(session, description=TAMIL, description_language="ta", ai_consent=True)
        outcome = await emb.embed_complaint(session, consented, embedder=fake, providers=translator)
        assert outcome.embedding.source == "translation_en" and translator.calls == 1
        await emb.embed_complaint(session, consented, embedder=fake, providers=translator)
        assert translator.calls == 1 and await _count(session) == 1
        assert consented.description == TAMIL


async def test_missing_signals_are_recorded_without_fabrication(auth_db, caplog):
    fake = emb.FakeEmbedder()
    caplog.set_level(logging.INFO, logger="app.intelligence.embeddings")
    async with auth_db() as session:
        tamil = await _store(session, description=TAMIL, description_language="ta", ai_consent=True)
        outcome = await emb.embed_complaint(session, tamil, embedder=fake, providers=object())
        assert outcome.missing_reason == emb.MISSING_TRANSLATION_UNAVAILABLE

        failing = _Translator(ProviderError("provider_timeout", True))
        outcome = await emb.embed_complaint(session, tamil, embedder=fake, providers=failing)
        assert outcome.missing_reason == emb.MISSING_TRANSLATION_FAILED

        empty = await _store(session, description="")
        assert (await emb.embed_complaint(session, empty, embedder=fake)).missing_reason == emb.MISSING_NO_TEXT

        english = await _store(session, description="Streetlight synthetic-private-text is dark.")
        outcome = await emb.embed_complaint(session, english, embedder=_BrokenModel("m", None))
        assert outcome.missing_reason == emb.MISSING_MODEL_UNAVAILABLE
        assert fake.calls == 0 and await _count(session) == 0
    assert "synthetic-private-text" not in caplog.text and TAMIL not in caplog.text


# ------------------------------------------------------------------ #
# Optional real model (downloads about 90 MB on first run)
# ------------------------------------------------------------------ #

@pytest.mark.skipif(os.environ.get("CIVICSTEIN_REAL_EMBEDDINGS") != "1", reason="set CIVICSTEIN_REAL_EMBEDDINGS=1")
def test_real_minilm_model_is_384d_and_semantic():
    model = emb.FastEmbedEmbedder("sentence-transformers/all-MiniLM-L6-v2", os.environ.get("CIVICSTEIN_EMBEDDING_CACHE"))
    leak, burst, light = model.embed(["water pipe leaking on the road", "burst water main", "streetlight not working"])
    assert len(leak) == 384 and math.isclose(_norm(leak), 1.0, rel_tol=1e-6)
    dot = lambda x, y: sum(i * j for i, j in zip(x, y))  # noqa: E731
    assert dot(leak, burst) > dot(leak, light)
