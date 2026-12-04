"""Schemas for incident reasoning: untrusted LLM output and the stored, validated result.

`ReasoningOutput` has no status, approval, priority, assignment or closure fields, so model output
cannot change workflow state. Unknown keys are ignored. Free text is clipped to its bound; wrong
types, unknown severities and missing required fields fail validation (`malformed_output`).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.intelligence.reasoning.risk_rules import Severity

MAX_HYPOTHESES = 3
MAX_RISKS = 8
MAX_REF_LEN = 16

HYPOTHESIS_STATUS = "unverified_hypothesis"
RISK_LABEL = "Scenario-based conditional risk, not a forecast or probability"

EvidenceStrength = Literal["weak", "moderate", "strong"]
Uncertainty = Literal["moderate", "high"]


class MalformedOutputError(Exception):
    """Model output failed schema validation. Treated as a non-retryable provider failure."""

    code = "malformed_output"
    retryable = False

    def __init__(self) -> None:
        super().__init__(self.code)


def _clip_text(value: object, limit: int) -> object:
    return value[:limit] if isinstance(value, str) else value


def _clip_list(value: object, max_items: int, item_limit: int) -> object:
    """Bound list size and item length. Non-list values are left for Pydantic to reject."""
    if not isinstance(value, list):
        return value
    return [item[:item_limit] if isinstance(item, str) else item for item in value[:max_items]]


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


# --------------------------------------------------------------------------- model output


class HypothesisOut(_Lenient):
    title: str = Field(min_length=1, max_length=120)
    mechanism: str = Field(min_length=1, max_length=600)
    observation_refs: list[str] = Field(default_factory=list, max_length=10)
    edge_refs: list[str] = Field(default_factory=list, max_length=10)
    citation_refs: list[str] = Field(default_factory=list, max_length=8)
    contradicting_evidence: list[str] = Field(default_factory=list, max_length=5)
    missing_evidence: list[str] = Field(default_factory=list, max_length=5)
    recommended_inspections: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("title", mode="before")
    @classmethod
    def _title(cls, v: object) -> object:
        return _clip_text(v, 120)

    @field_validator("mechanism", mode="before")
    @classmethod
    def _mechanism(cls, v: object) -> object:
        return _clip_text(v, 600)

    @field_validator("observation_refs", "edge_refs", mode="before")
    @classmethod
    def _refs10(cls, v: object) -> object:
        return _clip_list(v, 10, MAX_REF_LEN)

    @field_validator("citation_refs", mode="before")
    @classmethod
    def _refs8(cls, v: object) -> object:
        return _clip_list(v, 8, MAX_REF_LEN)

    @field_validator("contradicting_evidence", "missing_evidence", mode="before")
    @classmethod
    def _evidence(cls, v: object) -> object:
        return _clip_list(v, 5, 300)

    @field_validator("recommended_inspections", mode="before")
    @classmethod
    def _inspections(cls, v: object) -> object:
        return _clip_list(v, 4, 200)


class RiskOut(_Lenient):
    candidate_ref: str = Field(min_length=1, max_length=MAX_REF_LEN)
    summary: str = Field(default="", max_length=400)
    severity: Severity
    citation_refs: list[str] = Field(default_factory=list, max_length=8)
    uncertainty_note: str = Field(default="", max_length=300)
    recommended_action: str = Field(default="", max_length=200)

    @field_validator("candidate_ref", mode="before")
    @classmethod
    def _candidate(cls, v: object) -> object:
        return _clip_text(v, MAX_REF_LEN)

    @field_validator("severity", mode="before")
    @classmethod
    def _severity(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v: object) -> object:
        return _clip_text(v, 400)

    @field_validator("uncertainty_note", mode="before")
    @classmethod
    def _note(cls, v: object) -> object:
        return _clip_text(v, 300)

    @field_validator("recommended_action", mode="before")
    @classmethod
    def _action(cls, v: object) -> object:
        return _clip_text(v, 200)

    @field_validator("citation_refs", mode="before")
    @classmethod
    def _refs(cls, v: object) -> object:
        return _clip_list(v, 8, MAX_REF_LEN)


class ReasoningOutput(_Lenient):
    abstain: bool = False
    abstain_reason: str = Field(default="", max_length=300)
    hypotheses: list[HypothesisOut] = Field(default_factory=list, max_length=MAX_HYPOTHESES)
    risks: list[RiskOut] = Field(default_factory=list, max_length=MAX_RISKS)
    limitations: list[str] = Field(default_factory=list, max_length=6)
    # Set only by the validator below from the raw output; any model-supplied value is overwritten.
    hypotheses_truncated: int = Field(default=0, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _truncate(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        data["hypotheses_truncated"] = 0
        hyps = data.get("hypotheses")
        if isinstance(hyps, list) and len(hyps) > MAX_HYPOTHESES:
            data["hypotheses"] = hyps[:MAX_HYPOTHESES]
            data["hypotheses_truncated"] = len(hyps) - MAX_HYPOTHESES
        risks = data.get("risks")
        if isinstance(risks, list):
            data["risks"] = risks[:MAX_RISKS]
        return data

    @field_validator("abstain_reason", mode="before")
    @classmethod
    def _reason(cls, v: object) -> object:
        return _clip_text(v, 300)

    @field_validator("limitations", mode="before")
    @classmethod
    def _limits(cls, v: object) -> object:
        return _clip_list(v, 6, 300)


def parse_reasoning_output(raw: object) -> ReasoningOutput:
    """Validate a decoded JSON object from the model; raise `MalformedOutputError` on failure."""
    if not isinstance(raw, dict):
        raise MalformedOutputError()
    try:
        return ReasoningOutput.model_validate(raw)
    except ValidationError:
        raise MalformedOutputError() from None


# --------------------------------------------------------------------------- stored result


class StoredRef(BaseModel):
    """A citation id shown to the model (O/G/C/R) and the underlying id it maps to."""

    citation_id: str | None = Field(default=None, max_length=MAX_REF_LEN)
    underlying_id: str = Field(max_length=200)


class StoredHypothesis(BaseModel):
    title: str = Field(max_length=120)
    mechanism: str = Field(max_length=700)
    observation_refs: list[StoredRef] = Field(default_factory=list, max_length=10)
    edge_refs: list[StoredRef] = Field(default_factory=list, max_length=10)
    citation_refs: list[StoredRef] = Field(default_factory=list, max_length=8)
    contradicting_evidence: list[str] = Field(default_factory=list, max_length=5)
    missing_evidence: list[str] = Field(default_factory=list, max_length=5)
    recommended_inspections: list[str] = Field(default_factory=list, max_length=4)
    evidence_strength: EvidenceStrength
    verification_status: Literal["unverified_hypothesis"] = HYPOTHESIS_STATUS


class StoredRisk(BaseModel):
    candidate_ref: str = Field(max_length=MAX_REF_LEN)
    consequence: str = Field(max_length=200)
    affected_infrastructure: list[str] = Field(default_factory=list, max_length=20)
    edge_ids: list[str] = Field(default_factory=list, max_length=20)
    triggering_conditions: list[str] = Field(default_factory=list, max_length=20)
    citation_refs: list[StoredRef] = Field(default_factory=list, max_length=16)
    summary: str = Field(default="", max_length=400)
    severity: Severity
    severity_cap: Severity
    uncertainty: Uncertainty
    uncertainty_note: str = Field(default="", max_length=300)
    recommended_action: str = Field(default="", max_length=300)
    label: Literal["Scenario-based conditional risk, not a forecast or probability"] = RISK_LABEL


class ValidatedOutput(BaseModel):
    abstain: bool = False
    abstain_reason: str = ""
    hypotheses: list[StoredHypothesis] = Field(default_factory=list, max_length=MAX_HYPOTHESES)
    risks: list[StoredRisk] = Field(default_factory=list, max_length=MAX_RISKS)
    limitations: list[str] = Field(default_factory=list)
    removed_ref_count: int = 0
    unsupported_hypotheses: list[str] = Field(default_factory=list)
    dropped_risk_count: int = 0
    removed_sentence_count: int = 0

    @property
    def status(self) -> Literal["complete", "insufficient_evidence"]:
        """Abstaining model output is stored as insufficient evidence (Req 2.6)."""
        return "insufficient_evidence" if self.abstain else "complete"
