"""Synthetic media and helpers for reporting tests (no real citizen data)."""

from __future__ import annotations

import io
import random
import struct
import wave

import pytest_asyncio
from PIL import Image

from app.core.config import get_settings
from app.intelligence.providers import ProviderError
from app.intelligence.schemas import ClassificationResult, TranscriptionResult, VisionResult


def noise_jpeg(seed: int, size: tuple[int, int] = (64, 48)) -> bytes:
    rng = random.Random(seed)
    image = Image.new("RGB", size)
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(size[0] * size[1])])
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


def resized(data: bytes, size: tuple[int, int]) -> bytes:
    out = io.BytesIO()
    Image.open(io.BytesIO(data)).resize(size).save(out, "JPEG", quality=80)
    return out.getvalue()


def wav_bytes(seconds: float = 0.2) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", 0) for _ in range(int(8000 * seconds))))
    return out.getvalue()


def form(**overrides) -> dict:
    data = {"description": "Water is leaking from a pipe near the bus stop.", "language": "en",
            "latitude": "13.0827", "longitude": "80.2707", "accuracy": "12", "location_source": "device",
            "captured_at": "2026-12-03T05:00:00Z", "ai_consent": "true"}
    data.update({k: v for k, v in overrides.items() if v is not None})
    return {k: v for k, v in data.items() if v != "__omit__"}


async def submit(client, *, photo: bytes | None = b"default", audio: bytes | None = None, headers=None, **fields):
    files = {}
    if photo == b"default":
        photo = noise_jpeg(random.randrange(10**9))
    if photo is not None:
        files["photo"] = ("capture.jpg", photo, "image/jpeg")
    if audio is not None:
        files["audio"] = ("voice.wav", audio, "audio/wav")
    return await client.post("/api/v1/complaints", data=form(**fields), files=files or None, headers=headers or {})


class FakeProviders:
    """Scriptable providers. Each queue item is a result or a ProviderError."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.calls = {"transcribe": 0, "vision": 0, "classify": 0}
        self.script: dict[str, list] = {"transcribe": [], "vision": [], "classify": []}

    def _next(self, name, default):
        self.calls[name] += 1
        if self.script[name]:
            item = self.script[name].pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return default

    async def transcribe(self, audio, content_type, extension, language_hint):
        return self._next("transcribe", TranscriptionResult(original_text="kuzhaai udaindhu thanneer pogudhu", language="ta",
                                                             english_text="The pipe is broken and water is flowing."))

    async def analyze_image(self, image, content_type, citizen_text):
        return self._next("vision", VisionResult(description="Water pooling beside a road.", infrastructure_visible=True,
                                                 visible_damage=["standing water"],
                                                 candidate_domains=[{"domain": "water_supply", "confidence": 0.7}],
                                                 hazards=[], consistency="consistent", consistency_reason="Matches."))

    async def classify(self, citizen_text, evidence_notes):
        return self._next("classify", ClassificationResult(candidates=[{"domain": "water_supply", "confidence": 0.82},
                                                                       {"domain": "drainage", "confidence": 0.31}],
                                                           uncertain=False, summary="Possible pipe leak.",
                                                           safety_concern=False))


RATE_LIMITED = ProviderError("provider_rate_limited", True)
MALFORMED = ProviderError("malformed_output", False)


@pytest_asyncio.fixture
async def store(app):
    from app.modules.complaints.storage import MemoryEvidenceStore, get_evidence_store

    memory = MemoryEvidenceStore()
    app.dependency_overrides[get_evidence_store] = lambda: memory
    yield memory
    app.dependency_overrides.pop(get_evidence_store, None)
