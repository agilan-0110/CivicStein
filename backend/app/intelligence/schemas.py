"""Pydantic schemas that every AI provider response must satisfy (advisory only)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Domain = Literal["roads", "water_supply", "drainage", "streetlights", "electricity"]


def _clip(value: object, limit: int) -> object:
    return value[:limit] if isinstance(value, str) else value


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class DomainCandidate(_Lenient):
    domain: Domain
    confidence: float = Field(ge=0, le=1)


class TranscriptionResult(_Lenient):
    original_text: str = Field(max_length=6000)
    language: str = Field(max_length=16)
    english_text: str | None = Field(default=None, max_length=6000)


class TranslationResult(_Lenient):
    """English rendering of a non-English complaint, used only for embeddings."""

    english_text: str = Field(min_length=1, max_length=6000)


class VisionResult(_Lenient):
    description: str = Field(max_length=1200)
    infrastructure_visible: bool
    visible_damage: list[str] = Field(default_factory=list, max_length=10)
    candidate_domains: list[DomainCandidate] = Field(default_factory=list, max_length=5)
    hazards: list[str] = Field(default_factory=list, max_length=10)
    consistency: Literal["consistent", "inconsistent", "uncertain"]
    consistency_reason: str = Field(default="", max_length=600)

    @field_validator("description", "consistency_reason", mode="before")
    @classmethod
    def clip_text(cls, value: object) -> object:
        return _clip(value, 1200)

    @field_validator("visible_damage", "hazards", mode="before")
    @classmethod
    def clip_items(cls, value: object) -> object:
        if isinstance(value, list):
            return [str(item)[:200] for item in value[:10]]
        return value


class ClassificationResult(_Lenient):
    candidates: list[DomainCandidate] = Field(default_factory=list, max_length=5)
    uncertain: bool
    summary: str = Field(default="", max_length=600)
    safety_concern: bool = False

    @field_validator("summary", mode="before")
    @classmethod
    def clip_summary(cls, value: object) -> object:
        return _clip(value, 600)
