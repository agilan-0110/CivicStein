"""Sanitized Observations and Incident_Context for incident reasoning (Spec 07, Requirement 1.1-1.5).

An Observation describes one active member complaint using only its complaint reference, leading
domain, received time, distance from the incident centroid (rounded to 10 m), verification flags
and, when the complaint has AI consent, redacted English text plus AI-derived visible damage and
hazard labels. Reporter identity, guest credentials, evidence storage paths, signed URLs, media and
coordinates are never copied into an Observation.

Two kinds of text exist:
- Model text (`Observation.text_en`, labels): consented complaints only, redacted, may reach the LLM.
- Local text (`MemberSignal.local_text`, `IncidentContext.match_text`): every member's original
  description plus stored English text, used only for deterministic server-side rules (safety
  keywords, graph node matching, priority). It never leaves the server and is never serialized
  into Observations or the retrieval query.

A Tamil description is replaced by the English transcript or stored translation chosen by
`select_embedding_text`. When none exists, the original Tamil text is passed to the LLM (consented
only) tagged `lang="ta"` and is kept out of the English retrieval query.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.intelligence.correlation.rules import keyword_categories
from app.intelligence.correlation.scoring import haversine_m
from app.intelligence.embeddings import needs_english, select_embedding_text
from app.intelligence.priority import MemberSignal

MAX_TEXT_CHARS = 400
MAX_QUERY_CHARS = 500
MAX_LABELS = 10
LABEL_CHARS = 80
REDACTED = "[redacted]"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_HEX = re.compile(r"\b[0-9a-f]{24,}\b", re.IGNORECASE)  # token digests, hashes
_PATH = re.compile(r"(?<![\w])(?:[\w.-]+/){2,}[\w.-]+")  # storage-like paths a/b/c
_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d(?![\w])")
_DIGITS = re.compile(r"\d{6,}")
_TAMIL_RUN = re.compile(r"[\u0B80-\u0BFF]+")
_SPACE = re.compile(r"\s+")

# Verification flags that may be shown to the model (structured, no free text).
_BOOL_FLAGS = ("category_uncertain", "visible_hazards", "possible_safety_concern")


def redact(text: str) -> str:
    """Replace emails, URLs, UUIDs, long hex digests, path-like strings, phone numbers and long digit runs."""
    for pattern in (_EMAIL, _URL, _UUID, _HEX, _PATH, _PHONE, _DIGITS):
        text = pattern.sub(REDACTED, text)
    return _SPACE.sub(" ", text).strip()


def _labels(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    out: list[str] = []
    for v in values:
        if isinstance(v, str) and (s := redact(v)[:LABEL_CHARS]) and s not in out:
            out.append(s)
    return out[:MAX_LABELS]


def _latest_ok(analyses: Iterable[Any], kind: str, max_version: int) -> dict[str, Any] | None:
    best = None
    for a in analyses:
        if a.kind == kind and a.status == "ok" and a.version <= max_version:
            if best is None or a.version > best.version:
                best = a
    return dict(best.result or {}) if best is not None else None


def complaint_domain(c: Any) -> str | None:
    """Leading AI domain (same rule as the incidents module, duplicated to avoid an import cycle)."""
    cats = getattr(c, "preliminary_categories", None) or []
    first = cats[0] if cats else None
    domain = first.get("domain") if isinstance(first, dict) else None
    return domain if isinstance(domain, str) else None


# --------------------------------------------------------------------------- data types


@dataclass(frozen=True)
class MemberInput:
    """One active member complaint with its AIAnalysis rows (loaded from the database or built in tests)."""

    complaint: Any
    analyses: tuple[Any, ...] = ()


@dataclass(frozen=True)
class Observation:
    ref: str
    complaint_reference: str
    domain: str | None
    domain_source: str | None  # "ai" | "keyword" | None
    received_hours_ago: float
    distance_from_centroid_m: float | None
    flags: tuple[str, ...]
    consented: bool
    text_en: str | None = None
    text_lang: str | None = None  # "en", or "ta" when only the original Tamil text exists
    visible_damage: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()
    classification_summary: str | None = None

    def prompt_fields(self) -> dict[str, Any]:
        """Fields rendered inside the fenced <observation> item (ref is the fence id)."""
        out: dict[str, Any] = {
            "ref": self.ref,
            "complaint": self.complaint_reference,
            "domain": self.domain,
            "domain_inferred_by": self.domain_source,
            "received_hours_ago": self.received_hours_ago,
            "distance_from_centroid_m": self.distance_from_centroid_m,
            "flags": list(self.flags),
            "ai_consent": "yes" if self.consented else "no (structured fields only)",
        }
        if self.consented:
            if self.text_en:
                out["text_lang"] = self.text_lang
                out["text"] = self.text_en
            out["visible_damage"] = list(self.visible_damage)
            out["hazards"] = list(self.hazards)
            out["classification_summary"] = self.classification_summary
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref, "complaint_reference": self.complaint_reference, "domain": self.domain,
            "domain_source": self.domain_source, "received_hours_ago": self.received_hours_ago,
            "distance_from_centroid_m": self.distance_from_centroid_m, "flags": list(self.flags),
            "consented": self.consented, "text_en": self.text_en, "text_lang": self.text_lang,
            "visible_damage": list(self.visible_damage), "hazards": list(self.hazards),
            "classification_summary": self.classification_summary,
        }


@dataclass(frozen=True)
class InferredCategory:
    domain: str
    source: str  # "ai" or "keyword"
    complaint_reference: str
    inferred: bool = True


@dataclass(frozen=True)
class IncidentContext:
    incident_reference: str
    domains: tuple[str, ...]
    observations: tuple[Observation, ...]
    observed_symptoms: tuple[str, ...]  # what reporters and the image analysis described
    inferred_categories: tuple[InferredCategory, ...]  # inference, labelled separately
    retrieval_query: str  # English only, <= 500 chars, consented text and labels only
    limitations: tuple[str, ...] = ()
    # Server-side only (never sent to a provider or serialized into Observations).
    members: tuple[MemberSignal, ...] = field(default=(), repr=False)
    match_text: str = field(default="", repr=False)

    @property
    def observation_map(self) -> dict[str, str]:
        return {o.ref: o.complaint_reference for o in self.observations}

    @property
    def non_consented_count(self) -> int:
        return sum(1 for o in self.observations if not o.consented)


# --------------------------------------------------------------------------- building (pure)


def _english_text(complaint: Any, analyses: Sequence[Any]) -> tuple[str | None, str | None]:
    """(text, lang): English via select_embedding_text, else original Tamil tagged 'ta', else None."""
    selected = select_embedding_text(complaint, analyses)
    if selected is not None:
        return selected[0], "en"
    original = (getattr(complaint, "description", "") or "").strip()
    if original and needs_english(complaint):
        return original, "ta"
    return None, None


def local_text(complaint: Any, analyses: Sequence[Any] = ()) -> str:
    """Original description plus stored English text, for deterministic local rules only."""
    parts = [(getattr(complaint, "description", "") or "").strip()]
    selected = select_embedding_text(complaint, analyses)
    if selected is not None:
        parts.append(selected[0])
    return "\n".join(p for p in parts if p)


def _flags(complaint: Any) -> tuple[tuple[str, ...], frozenset[str]]:
    raw = getattr(complaint, "verification_flags", None) or {}
    shown: list[str] = []
    for name in _BOOL_FLAGS:
        if raw.get(name) is True:
            shown.append(name)
    consistency = raw.get("image_text_consistency")
    if consistency in ("inconsistent", "uncertain"):
        shown.append(f"image_text_{consistency}")
    if getattr(complaint, "safety_exception_reason", None):
        shown.append("safety_exception")
    signals = frozenset(n for n in _BOOL_FLAGS if raw.get(n) is True)
    return tuple(shown), signals


def _clean_query_part(text: str) -> str:
    return _SPACE.sub(" ", _TAMIL_RUN.sub(" ", text)).strip()


def build_context(
    members: Sequence[MemberInput],
    *,
    incident_reference: str = "",
    incident_domains: Sequence[str] = (),
    centroid: tuple[float | None, float | None] | None = None,
    now: datetime | None = None,
) -> IncidentContext:
    """Build sanitized Observations and the Incident_Context. Pure: no I/O, no provider call."""
    now = now or utcnow()
    observations: list[Observation] = []
    signals: list[MemberSignal] = []
    symptoms: list[str] = []
    inferred: list[InferredCategory] = []
    query_parts: list[str] = []
    match_parts: list[str] = []

    for index, member in enumerate(members, start=1):
        c = member.complaint
        analyses = tuple(member.analyses)
        version = int(getattr(c, "analysis_version", 1) or 1)
        reference = str(c.reference)
        consented = bool(getattr(c, "ai_consent", False))
        local = local_text(c, analyses)

        domain, source = complaint_domain(c), "ai"
        if domain is None:
            keyword = sorted(keyword_categories(local))
            domain, source = (keyword[0], "keyword") if keyword else (None, None)
        if domain:
            inferred.append(InferredCategory(domain, source or "keyword", reference))

        distance = None
        lat, lon = getattr(c, "latitude", None), getattr(c, "longitude", None)
        if centroid and None not in centroid and lat is not None and lon is not None:
            distance = float(round(haversine_m(lat, lon, centroid[0], centroid[1]), -1))  # type: ignore[arg-type]

        received = c.received_at
        if received.tzinfo is None and now.tzinfo is not None:
            received = received.replace(tzinfo=now.tzinfo)
        hours = round(max(0.0, (now - received).total_seconds() / 3600.0), 1)

        shown_flags, flag_signals = _flags(c)
        vision = _latest_ok(analyses, "vision", version) or {}
        classification = _latest_ok(analyses, "classification", version) or {}
        hazards_all = _labels(vision.get("hazards"))

        text_en = lang = summary = None
        damage: list[str] = []
        hazards: list[str] = []
        if consented:
            raw_text, lang = _english_text(c, analyses)
            text_en = redact(raw_text)[:MAX_TEXT_CHARS] if raw_text else None
            if not text_en:
                lang = None
            damage = _labels(vision.get("visible_damage"))
            hazards = hazards_all
            s = classification.get("summary")
            summary = redact(s)[:300] if isinstance(s, str) and s.strip() else None
            symptoms.extend(x for x in [*damage, *hazards] if x not in symptoms)
            if text_en and lang == "en":
                symptoms.append(text_en[:120])
                query_parts.append(text_en)
            query_parts.extend(damage)

        observations.append(Observation(
            ref=f"O{index}", complaint_reference=reference, domain=domain, domain_source=source,
            received_hours_ago=hours, distance_from_centroid_m=distance, flags=shown_flags,
            consented=consented, text_en=text_en, text_lang=lang, visible_damage=tuple(damage),
            hazards=tuple(hazards), classification_summary=summary,
        ))
        signals.append(MemberSignal(
            complaint_reference=reference, domain=domain, received_at=received, flags=flag_signals,
            hazards=tuple(hazards_all), has_safety_exception=bool(getattr(c, "safety_exception_reason", None)),
            local_text=local,
        ))
        match_parts.append(local)
        match_parts.extend(_labels(vision.get("visible_damage")))

    domains = list(dict.fromkeys([d for d in incident_domains if d] + [o.domain for o in observations if o.domain]))
    limitations: list[str] = []
    missing = sum(1 for o in observations if not o.consented)
    if missing:
        noun = "complaint" if missing == 1 else "complaints"
        limitations.append(
            f"{missing} {noun} contributed no text (no AI consent); only category, flags, timing and distance were used."
        )
    query = _clean_query_part(" ".join(_clean_query_part(p) for p in query_parts if p))[:MAX_QUERY_CHARS].strip()

    return IncidentContext(
        incident_reference=incident_reference,
        domains=tuple(domains),
        observations=tuple(observations),
        observed_symptoms=tuple(symptoms),
        inferred_categories=tuple(inferred),
        retrieval_query=query,
        limitations=tuple(limitations),
        members=tuple(signals),
        match_text="\n".join(p for p in match_parts if p),
    )


def extend_query(query: str, labels: Iterable[str]) -> str:
    """Append English node labels to a retrieval query, keeping it Tamil-free and <= 500 chars."""
    parts = [query] + [_clean_query_part(label) for label in labels]
    return _clean_query_part(" ".join(p for p in parts if p))[:MAX_QUERY_CHARS].strip()


# --------------------------------------------------------------------------- loading


async def load_members(db: AsyncSession, incident_id: uuid.UUID) -> list[MemberInput]:
    """Active member complaints ordered by membership time, then complaint reference."""
    from app.intelligence.models import AIAnalysis
    from app.modules.complaints.models import Complaint
    from app.modules.incidents.models import IncidentComplaint

    rows = (await db.execute(
        select(Complaint, IncidentComplaint.created_at)
        .join(IncidentComplaint, IncidentComplaint.complaint_id == Complaint.id)
        .where(IncidentComplaint.incident_id == incident_id, IncidentComplaint.removed_at.is_(None))
    )).all()
    rows.sort(key=lambda r: (r[1], r[0].reference))
    ids = [r[0].id for r in rows]
    by_complaint: dict[uuid.UUID, list[Any]] = {cid: [] for cid in ids}
    if ids:
        for a in await db.scalars(select(AIAnalysis).where(AIAnalysis.complaint_id.in_(ids))):
            by_complaint[a.complaint_id].append(a)
    return [MemberInput(r[0], tuple(by_complaint[r[0].id])) for r in rows]


async def build_incident_context(db: AsyncSession, incident: Any, *, now: datetime | None = None) -> IncidentContext:
    members = await load_members(db, incident.id)
    return build_context(
        members,
        incident_reference=incident.reference,
        incident_domains=list(incident.domains or []),
        centroid=(incident.centroid_latitude, incident.centroid_longitude),
        now=now,
    )


__all__ = [
    "IncidentContext", "InferredCategory", "MemberInput", "Observation", "build_context",
    "build_incident_context", "extend_query", "load_members", "local_text", "redact",
]
