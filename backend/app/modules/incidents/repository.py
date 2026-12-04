"""Incident and membership persistence helpers (Spec 05).

Shared by the correlation engine and the staff decision endpoints. Helpers
flush but never commit; the caller owns the transaction. Membership history
is retained: removal sets `removed_at`, it never deletes rows.
"""

from __future__ import annotations

import secrets
import uuid
from collections import Counter
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.modules.complaints.models import Complaint
from app.modules.incidents.models import (
    INCIDENT_MERGED,
    INCIDENT_OPEN,
    Incident,
    IncidentComplaint,
    IncidentEvent,
)

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_REFERENCE_ATTEMPTS = 8


class IncidentReferenceExhaustedError(RuntimeError):
    """Raised when no unused incident reference could be generated."""


def new_incident_reference(now: datetime | None = None) -> str:
    """`INC-YYYY-XXXXXXXX` from a CSPRNG (32^8 ≈ 1.1e12 values per year)."""
    year = (now or utcnow()).year
    return f"INC-{year}-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


async def unused_incident_reference(session: AsyncSession) -> str:
    """Generate a reference not yet in use. The unique constraint still guards races."""
    for _ in range(_REFERENCE_ATTEMPTS):
        reference = new_incident_reference()
        if await session.scalar(select(Incident.id).where(Incident.reference == reference)) is None:
            return reference
    raise IncidentReferenceExhaustedError("Could not allocate an incident reference.")


def incident_is_open() -> ColumnElement[bool]:
    """The single filter for active incidents. Merged incidents are excluded from
    active lists, overview counts, the chaining guard, history signals and joining."""
    return Incident.status == INCIDENT_OPEN


def is_open(incident: Incident | None) -> bool:
    return incident is not None and incident.status == INCIDENT_OPEN


def mark_merged(incident: Incident, target: Incident) -> None:
    """Set both lifecycle fields together (ck_incidents_merged_consistent)."""
    incident.status = INCIDENT_MERGED
    incident.merged_into_id = target.id
    incident.updated_at = utcnow()


async def open_incident_reference_for_complaint(session: AsyncSession, complaint_id: uuid.UUID) -> str | None:
    """Reference of the open incident holding the complaint's active membership.

    Merged incidents hold no active membership, so a complaint moved by a merge
    resolves to the surviving incident.
    """
    return await session.scalar(
        select(Incident.reference)
        .join(IncidentComplaint, IncidentComplaint.incident_id == Incident.id)
        .where(
            IncidentComplaint.complaint_id == complaint_id,
            IncidentComplaint.removed_at.is_(None),
            # Closed incidents keep memberships, so citizens still see the
            # reference after closure (Spec 09); merged ones hold none.
            Incident.status != INCIDENT_MERGED,
        )
    )


async def active_membership(session: AsyncSession, complaint_id: uuid.UUID) -> IncidentComplaint | None:
    return await session.scalar(
        select(IncidentComplaint).where(
            IncidentComplaint.complaint_id == complaint_id, IncidentComplaint.removed_at.is_(None)
        )
    )


async def active_memberships(
    session: AsyncSession, complaint_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, IncidentComplaint]:
    ids = list(set(complaint_ids))
    if not ids:
        return {}
    rows = await session.scalars(
        select(IncidentComplaint).where(
            IncidentComplaint.complaint_id.in_(ids), IncidentComplaint.removed_at.is_(None)
        )
    )
    return {row.complaint_id: row for row in rows}


async def active_member_ids(session: AsyncSession, incident_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(IncidentComplaint.complaint_id)
        .where(IncidentComplaint.incident_id == incident_id, IncidentComplaint.removed_at.is_(None))
        .order_by(IncidentComplaint.created_at, IncidentComplaint.complaint_id)
    )
    return list(rows)


async def lock_incident(session: AsyncSession, incident_id: uuid.UUID) -> Incident | None:
    """Row lock on PostgreSQL (`FOR UPDATE`); a plain read on SQLite."""
    return await session.scalar(
        select(Incident).where(Incident.id == incident_id).with_for_update().execution_options(populate_existing=True)
    )


async def create_incident(
    session: AsyncSession,
    *,
    domains: Iterable[str],
    created_by_type: str = "system",
) -> Incident:
    domain_list = sorted(set(domains))
    incident = Incident(
        reference=await unused_incident_reference(session),
        status=INCIDENT_OPEN,
        domains=domain_list,
        primary_domain=domain_list[0] if domain_list else None,
        title=_title(domain_list[:1]),
        created_by_type=created_by_type,
    )
    session.add(incident)
    await session.flush()
    return incident


async def add_membership(
    session: AsyncSession,
    *,
    incident_id: uuid.UUID,
    complaint_id: uuid.UUID,
    source: str,
    reason: str | None = None,
    added_by_user_id: uuid.UUID | None = None,
) -> IncidentComplaint:
    """Insert an active membership. Raises IntegrityError if one already exists.

    Runs in a savepoint so a constraint violation leaves the outer transaction
    usable; callers decide whether to retry or report a conflict.
    """
    membership = IncidentComplaint(
        incident_id=incident_id,
        complaint_id=complaint_id,
        source=source,
        reason=reason[:500] if reason else None,
        added_by_user_id=added_by_user_id,
    )
    async with session.begin_nested():
        session.add(membership)
        await session.flush()
    return membership


async def remove_membership(
    session: AsyncSession,
    membership: IncidentComplaint,
    *,
    reason: str,
    removed_by_user_id: uuid.UUID | None = None,
) -> IncidentComplaint:
    membership.removed_at = utcnow()
    membership.removed_reason = reason[:500]
    membership.removed_by_user_id = removed_by_user_id
    await session.flush()
    return membership


def add_event(
    session: AsyncSession,
    *,
    incident_id: uuid.UUID,
    event_type: str,
    reason: str | None,
    actor_user_id: uuid.UUID | None = None,
    candidate_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> IncidentEvent:
    event = IncidentEvent(
        incident_id=incident_id,
        candidate_id=candidate_id,
        event_type=event_type,
        actor_type="user" if actor_user_id else "system",
        actor_user_id=actor_user_id,
        reason=reason[:500] if reason else None,
        detail=detail or {},
    )
    session.add(event)
    return event


def _title(domains: list[str]) -> str:
    if not domains:
        return "Grouped reports"
    return f"Grouped {domains[0].replace('_', ' ')} reports"


async def refresh_incident_summary(
    session: AsyncSession,
    incident: Incident,
    *,
    member_domains: dict[uuid.UUID, str | None] | None = None,
    extra_domains: Iterable[str] = (),
) -> Incident:
    """Recompute centroid, domains and primary domain from active members.

    `member_domains` maps complaint id -> its leading category (None when unknown).
    Domains are only ever added here, never removed, so the scope used for staff
    access does not silently shrink; splits are handled by the caller.
    A merged incident is left unchanged: it has no active members to summarize.
    """
    if not is_open(incident):
        return incident
    member_ids = await active_member_ids(session, incident.id)
    coords = (
        await session.execute(
            select(Complaint.latitude, Complaint.longitude).where(
                Complaint.id.in_(member_ids), Complaint.latitude.is_not(None), Complaint.longitude.is_not(None)
            )
        )
    ).all() if member_ids else []
    if coords:
        incident.centroid_latitude = sum(lat for lat, _ in coords) / len(coords)
        incident.centroid_longitude = sum(lon for _, lon in coords) / len(coords)
    counts = Counter(d for cid, d in (member_domains or {}).items() if d and cid in set(member_ids))
    domains = set(incident.domains or []) | set(extra_domains) | set(counts)
    incident.domains = sorted(domains)
    if counts:
        top = max(sorted(counts), key=lambda d: counts[d])
        incident.primary_domain = top
    elif incident.primary_domain is None and incident.domains:
        incident.primary_domain = incident.domains[0]
    incident.title = _title([incident.primary_domain] if incident.primary_domain else [])
    incident.updated_at = utcnow()
    await session.flush()
    return incident
