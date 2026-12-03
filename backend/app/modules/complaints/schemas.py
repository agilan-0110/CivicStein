from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class SubmitResponse(BaseModel):
    reference: str
    status: str
    received_at: datetime
    ai_processing: Literal["queued", "not_requested"]
    # Returned once, to guests only. Store it safely; it cannot be shown again.
    tracking_credential: str | None = None


class StatusEntry(BaseModel):
    from_status: str | None
    to_status: str
    actor_type: str
    note: str | None
    created_at: datetime


class EvidenceRead(BaseModel):
    id: uuid.UUID
    kind: str
    content_type: str
    size_bytes: int
    captured_at: datetime | None
    possible_duplicate: bool


class AIInsights(BaseModel):
    """Advisory only. AI output is a hypothesis, never a verified finding."""

    transcript: dict[str, Any] | None = None
    vision: dict[str, Any] | None = None
    classification: dict[str, Any] | None = None
    steps: dict[str, str] = {}


class ComplaintSummary(BaseModel):
    reference: str
    status: str
    ai_status: str
    description: str
    preliminary_categories: list[dict[str, Any]]
    landmark: str | None
    received_at: datetime


class ComplaintDetail(ComplaintSummary):
    submission_type: str
    description_language: str
    latitude: float | None
    longitude: float | None
    gps_accuracy_m: float | None
    location_source: str
    captured_at: datetime | None
    safety_exception_reason: str | None
    ai_consent: bool
    verification_flags: dict[str, Any]
    history: list[StatusEntry]
    evidence: list[EvidenceRead]
    ai: AIInsights
    # Only the reference of the incident this report is grouped under; never other reports.
    incident_reference: str | None = None


class ComplaintList(BaseModel):
    items: list[ComplaintSummary]
    total: int
    page: int
    page_size: int


class SignedUrl(BaseModel):
    url: str
    expires_in: int
