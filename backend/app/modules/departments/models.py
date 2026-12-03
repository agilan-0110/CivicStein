"""The five fixed CivicStein infrastructure domains."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow

# Fixed IDs keep the seed idempotent across environments (migration 0002).
DEPARTMENT_SEED: tuple[tuple[uuid.UUID, str, str], ...] = (
    (uuid.UUID("6a1f0c3e-0001-4c5e-9a00-000000000001"), "roads", "Roads"),
    (uuid.UUID("6a1f0c3e-0002-4c5e-9a00-000000000002"), "water_supply", "Water Supply"),
    (uuid.UUID("6a1f0c3e-0003-4c5e-9a00-000000000003"), "drainage", "Drainage"),
    (uuid.UUID("6a1f0c3e-0004-4c5e-9a00-000000000004"), "streetlights", "Streetlights"),
    (uuid.UUID("6a1f0c3e-0005-4c5e-9a00-000000000005"), "electricity", "Electricity"),
)
DEPARTMENT_NAMES: dict[uuid.UUID, str] = {dep_id: name for dep_id, _, name in DEPARTMENT_SEED}


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
