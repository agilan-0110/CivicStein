"""Request and response models for plans, tasks, evidence and closure. No reporter identity anywhere."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.modules.incidents.schemas import MAX_REASON_LENGTH, ReasonBody

EVIDENCE_NOTE = ("Photos, GPS and capture times document the work. They are not proof that a repair is technically "
                 "complete; an authorized supervisor verifies each task.")
SLA_NOTE = "Demonstration targets, not official municipal commitments. Computed when requested."


class OptionalNote(BaseModel):
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class AssignBody(BaseModel):
    assignee_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class CancelBody(ReasonBody):
    kind: Literal["not_required", "invalid"]


class ProposeBody(BaseModel):
    """Optional supervisor correction of the departments involved; a reason is then required."""

    departments: list[Literal["roads", "water_supply", "drainage", "streetlights", "electricity"]] | None = Field(
        default=None, min_length=1, max_length=5)
    reason: str | None = Field(default=None, max_length=MAX_REASON_LENGTH)


class PlanStepsBody(ReasonBody):
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=20)


class NoticeBody(ReasonBody):
    notice: str | None = Field(default=None, max_length=280)

    @field_validator("notice")
    @classmethod
    def _strip_notice(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class PlanRead(BaseModel):
    incident_reference: str
    version: int
    status: str
    rules_version: str
    intelligence_version: int | None
    cross_department: bool
    departments: list[str]
    steps: list[dict[str, Any]]
    stages: dict[str, int]
    basis: dict[str, Any]
    change_reason: str | None
    approved_at: datetime | None
    approval_reason: str | None
    created_at: datetime
    note: str


class PlanList(BaseModel):
    incident_reference: str
    items: list[PlanRead]
    can_propose: bool
    can_approve: bool


class TaskLink(BaseModel):
    reference: str
    title: str
    department: str
    status: str
    kind: str
    satisfied: bool


class SlaRead(BaseModel):
    response_due_at: datetime
    resolution_due_at: datetime
    response_overdue: bool
    resolution_overdue: bool
    note: str = SLA_NOTE


class TaskSummary(BaseModel):
    reference: str
    incident_reference: str
    department: str
    department_name: str
    title: str
    task_type: str
    priority_band: str
    mandatory: bool
    safety: bool
    conditional: bool
    status: str
    assigned_to_me: bool
    assignee_name: str | None
    created_at: datetime
    updated_at: datetime
    sla: SlaRead | None


class TaskList(BaseModel):
    items: list[TaskSummary]
    total: int
    page: int
    page_size: int
    scope: str


class EvidenceItem(BaseModel):
    id: uuid.UUID
    phase: str
    content_type: str | None
    size_bytes: int | None
    latitude: float | None
    longitude: float | None
    gps_accuracy_m: float | None
    captured_at: datetime | None
    notes: str | None
    from_complaint: bool
    possible_duplicate: bool
    created_at: datetime


class TaskEventRead(BaseModel):
    event_type: str
    from_status: str | None
    to_status: str | None
    actor_name: str | None
    reason: str | None
    created_at: datetime


class TaskPermissions(BaseModel):
    can_act: bool
    can_manage: bool
    allowed_actions: list[str]


class TaskDetail(TaskSummary):
    description: str
    requires_before: bool
    requires_after: bool
    evidence_exception_reason: str | None
    cancellation_kind: str | None
    status_reason: str | None
    work_notes: str | None
    source_refs: list[dict[str, Any]]
    prerequisites: list[TaskLink]
    dependents: list[TaskLink]
    blocked_by: list[str]
    evidence: list[EvidenceItem]
    events: list[TaskEventRead]
    permissions: TaskPermissions
    assigned_at: datetime | None
    acknowledged_at: datetime | None
    started_at: datetime | None
    submitted_at: datetime | None
    completed_at: datetime | None
    evidence_note: str = EVIDENCE_NOTE


class Assignee(BaseModel):
    id: uuid.UUID
    name: str
    role: str


class GraphTask(BaseModel):
    reference: str
    step_key: str
    title: str
    department: str
    task_type: str
    status: str
    mandatory: bool
    safety: bool
    conditional: bool
    stage: int
    blocked_by: list[str]


class GraphDependency(BaseModel):
    source: str  # prerequisite task reference
    target: str  # dependent task reference
    kind: str
    satisfied: bool


class RepairGraph(BaseModel):
    incident_reference: str
    plan_version: int | None
    tasks: list[GraphTask]
    dependencies: list[GraphDependency]


class Gate(BaseModel):
    code: str
    passed: bool
    message: str
    tasks: list[str] = Field(default_factory=list)


class ClosureCheck(BaseModel):
    incident_reference: str
    status: str
    can_close: bool
    gates: list[Gate]
    cancelled_mandatory: list[str]
    can_approve_closure: bool


class ClosureResult(BaseModel):
    incident_reference: str
    status: str
    closed_at: datetime
    cancelled_mandatory: list[str]
    complaints_updated: int


class NoticeResult(BaseModel):
    incident_reference: str
    public_notice: str | None
    updated_at: datetime
