"""Advisory complaint pipeline: transcription -> vision -> classification -> finalize.

Each step stores a versioned AIAnalysis and is skipped on retry once it has an
'ok' result, so reprocessing is idempotent. Provider failure never rejects a
complaint; it always ends in 'awaiting_review'.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.intelligence.models import AIAnalysis
from app.intelligence.providers import ProviderError
from app.modules.complaints.media import sniff_audio
from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence

logger = logging.getLogger(__name__)
PIPELINE_VERSION = 1


async def _existing(db: AsyncSession, complaint_id: uuid.UUID, kind: str) -> AIAnalysis | None:
    return await db.scalar(
        select(AIAnalysis).where(
            AIAnalysis.complaint_id == complaint_id, AIAnalysis.kind == kind, AIAnalysis.version == PIPELINE_VERSION
        )
    )


async def _record(db: AsyncSession, complaint_id: uuid.UUID, kind: str, status: str, *, provider: str | None = None,
                  model: str | None = None, result: dict[str, Any] | None = None, error_code: str | None = None) -> AIAnalysis:
    analysis = AIAnalysis(complaint_id=complaint_id, kind=kind, version=PIPELINE_VERSION, status=status,
                          provider=provider, model=model, result=result or {}, error_code=error_code)
    db.add(analysis)
    await db.commit()
    return analysis


async def _transition(db: AsyncSession, complaint: Complaint, to_status: str, note: str) -> None:
    db.add(ComplaintStatusHistory(complaint_id=complaint.id, from_status=complaint.status, to_status=to_status,
                                  actor_type="system", note=note))
    complaint.status = to_status


async def run_complaint_pipeline(db: AsyncSession, complaint_id: uuid.UUID, store: Any, providers: Any,
                                 *, final_attempt: bool) -> None:
    complaint = await db.get(Complaint, complaint_id)
    if complaint is None or complaint.status == "awaiting_review":
        return  # already finalized: idempotent no-op
    if complaint.status == "submitted":
        await _transition(db, complaint, "processing", "Queued for advisory AI review.")
        complaint.ai_status = "processing"
        await db.commit()

    evidence = list(await db.scalars(select(Evidence).where(Evidence.complaint_id == complaint.id)))
    photo = next((e for e in evidence if e.kind == "photo"), None)
    audio = next((e for e in evidence if e.kind == "audio"), None)
    settings = providers.settings

    async def step(kind: str, provider: str, model: str, call) -> dict[str, Any] | None:
        done = await _existing(db, complaint.id, kind)
        if done is not None:
            return done.result if done.status == "ok" else None
        if not complaint.ai_consent:
            await _record(db, complaint.id, kind, "skipped", error_code="no_consent")
            return None
        try:
            result = (await call()).model_dump(mode="json")
        except ProviderError as exc:
            if exc.retryable and not final_attempt:
                raise
            await _record(db, complaint.id, kind, "failed", provider=provider, model=model, error_code=exc.code)
            return None
        except KeyError:
            await _record(db, complaint.id, kind, "failed", provider=provider, model=model, error_code="media_unavailable")
            return None
        await _record(db, complaint.id, kind, "ok", provider=provider, model=model, result=result)
        return result

    transcript = None
    if audio is not None:
        async def transcribe():
            data = await store.download(audio.storage_path)
            sniffed = sniff_audio(data) or (audio.content_type, "webm")
            return await providers.transcribe(data, sniffed[0], sniffed[1], complaint.description_language)
        transcript = await step("transcription", "groq", settings.GROQ_TRANSCRIPTION_MODEL, transcribe)

    citizen_text = complaint.description.strip()
    if transcript:
        spoken = transcript.get("english_text") or transcript.get("original_text") or ""
        citizen_text = (citizen_text + "\n" + spoken).strip()

    vision = None
    if photo is not None:
        async def analyze():
            return await providers.analyze_image(await store.download(photo.storage_path), photo.content_type, citizen_text)
        vision = await step("vision", "gemini", settings.GEMINI_VISION_MODEL, analyze)

    notes = ""
    if vision:
        notes = f"Photo description: {vision.get('description', '')}. Visible damage: {', '.join(vision.get('visible_damage', []))}."
    classification = None
    if citizen_text or notes:
        classification = await step("classification", "groq", settings.GROQ_TEXT_MODEL,
                                    lambda: providers.classify(citizen_text, notes))

    await finalize(db, complaint.id, transcript, vision, classification)


async def finalize(db: AsyncSession, complaint_id: uuid.UUID, transcript: dict | None = None,
                   vision: dict | None = None, classification: dict | None = None) -> None:
    complaint = await db.get(Complaint, complaint_id)
    if complaint is None or complaint.status == "awaiting_review":
        return
    analyses = list(await db.scalars(select(AIAnalysis).where(AIAnalysis.complaint_id == complaint_id)))
    statuses = {a.status for a in analyses}
    if not complaint.ai_consent:
        complaint.ai_status = "skipped"
    elif analyses and statuses == {"ok"}:
        complaint.ai_status = "complete"
    elif "ok" in statuses:
        complaint.ai_status = "partial"
    else:
        complaint.ai_status = "unavailable"

    candidates: list[dict[str, Any]] = []
    uncertain = True
    if classification:
        candidates = classification.get("candidates", [])
        uncertain = bool(classification.get("uncertain", True))
    elif vision:
        candidates = vision.get("candidate_domains", [])
    complaint.preliminary_categories = sorted(candidates, key=lambda c: -c.get("confidence", 0))[:5]

    flags = dict(complaint.verification_flags or {})
    flags["category_uncertain"] = uncertain or not candidates
    if vision:
        flags["image_text_consistency"] = vision.get("consistency", "uncertain")
        flags["visible_hazards"] = bool(vision.get("hazards"))
    if classification and classification.get("safety_concern"):
        flags["possible_safety_concern"] = True
    complaint.verification_flags = flags

    note = {
        "complete": "Advisory AI review finished.",
        "partial": "Advisory AI review partly finished; staff will review.",
        "unavailable": "AI review unavailable; staff will review manually.",
        "skipped": "AI review not requested; staff will review manually.",
    }[complaint.ai_status]
    await _transition(db, complaint, "awaiting_review", note)
    await db.commit()
