"""Import every ORM model so Base.metadata is complete (Alembic, tests)."""

from app.modules.audit.models import AuditLog  # noqa: F401
from app.modules.auth.models import ActivationToken, AuthSession, RateLimitCounter  # noqa: F401
from app.modules.departments.models import Department  # noqa: F401
from app.modules.users.models import User  # noqa: F401
