"""Staff-facing incident and correlation schemas (Spec 05, Requirements 4 and 6).

Responses never carry reporter identity, guest credentials, evidence links or
raw media. Coordinates are rounded to 4 decimal places (about 10 m).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

MAX_REASON_LENGTH = 500
MAX_SPLIT_COMPLAINTS = 50

GROUPING_NOTE = (
    "Grouping organises related reports. It does not establish a root cause "
    "or authorize a repair plan; field inspection confirms causes."
)


class ReasonBody(BaseModel):
    reason: str = Field(min_length=1, max_length=MAX_REASON_LENGTH)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A reason is required.")
        return value


class MergeBody(ReasonBody):
    target_reference: str = Field(min_length=1, max_length=20)


class SplitBody(ReasonBody):
    complaint_references: list[str] = Field(min_length=1, max_length=MAX_SPLIT_COMPLAINTS)
    mode: Literal["new_incident", "standalone"] = "new_incident"


class ComplaintBrief(BaseModel):
    """Sanitized complaint fields for staff triage. No reporter identity or media links."""

    reference: str
    status: str
    ai_status: str
    domain: str | None
    description_excerpt: str
    received_at: datetime
    latitude: float | None
    longitude: float | None
    gps_accuracy_m: float | None
    distance_from_centroid_m: float | None = None


class MemberRead(ComplaintBrief):
    membership_source: str
    joined_at: datetime


class IncidentSummary(BaseModel):
    reference: str
    status: Literal["open", "merged", "closed"]
    title: str
    domains: list[str]
    primary_domain: str | None
    centroid_latitude: float | None
    centroid_longitude: float | None
    active_complaints: int
    merged_into_reference: str | None
    created_by_type: str
    created_at: datetime
    updated_at: datetime
    # Spec 07: heuristic priority from the newest intelligence result (null until one finishes).
    priority_score: float | None = None
    priority_band: Literal["critical", "high", "moderate", "low"] | None = None
    priority_override: bool = False


class IncidentList(BaseModel):
    items: list[IncidentSummary]
    total: int
    page: int
    page_size: int


class IncidentDetail(IncidentSummary):
    complaints: list[MemberRead]
    pending_candidates: int
    note: str = GROUPING_NOTE


class ComponentRead(BaseModel):
    score: float | None
    weight: float | None
    missing: bool
    explanation: str | None
    evidence: dict[str, Any]


class CandidateRead(BaseModel):
    id: uuid.UUID
    status: str
    complaint: ComplaintBrief
    related_complaint: ComplaintBrief
    complaint_incident_reference: str | None
    related_incident_reference: str | None
    total_score: float
    components: dict[str, ComponentRead]
    missing: list[str]
    best_domains: list[str] | None
    eligible: bool
    auto_eligible: bool
    cross_category: bool
    requires_supervisor: bool
    distance_m: float | None
    engine_version: str
    rules_version: str
    decided_at: datetime | None
    decision_reason: str | None
    created_at: datetime
    note: str


class CandidateList(BaseModel):
    items: list[CandidateRead]
    total: int
    page: int
    page_size: int


class DecisionResult(BaseModel):
    candidate: CandidateRead
    incident_reference: str | None
    created_incident: bool = False
    note: str = GROUPING_NOTE


class MergeResult(BaseModel):
    source_reference: str
    target_reference: str
    moved_complaints: list[str]
    note: str = GROUPING_NOTE


class SplitResult(BaseModel):
    incident_reference: str
    new_incident_reference: str | None
    removed_complaints: list[str]
    note: str = GROUPING_NOTE


class HistoryEntry(BaseModel):
    kind: Literal["event", "audit"]
    type: str
    actor_type: str
    actor_user_id: uuid.UUID | None
    reason: str | None
    detail: dict[str, Any]
    created_at: datetime


class IncidentHistory(BaseModel):
    reference: str
    items: list[HistoryEntry]


class StaffOverview(BaseModel):
    """Counts computed from stored rows within the caller's scope. No estimates."""

    active_incidents: int
    complaints_in_active_incidents: int
    pending_proposals: int
    pending_cross_category: int
    auto_grouped: int
    approved: int
    rejected: int
    scope: str
    # Spec 07 (open in-scope incidents): heuristic priority bands and intelligence result states.
    priority_bands: dict[str, int] = Field(default_factory=dict)
    intelligence: dict[str, int] = Field(default_factory=dict)


class ReprocessResponse(BaseModel):
    reference: str
    previous_version: int
    analysis_version: int
    status: str
    job_status: Literal["queued"] = "queued"
