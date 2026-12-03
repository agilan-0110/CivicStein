from __future__ import annotations

import uuid

from pydantic import BaseModel


class DepartmentRead(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    user_count: int | None = None
