"""Import every ORM model so Base.metadata is complete (Alembic, tests)."""

from app.modules.audit.models import AuditLog  # noqa: F401
from app.modules.auth.models import ActivationToken, AuthSession, RateLimitCounter  # noqa: F401
from app.modules.departments.models import Department  # noqa: F401
from app.modules.users.models import User  # noqa: F401
from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence  # noqa: F401
from app.intelligence.models import AIAnalysis  # noqa: F401
from app.workers.models import ProcessingJob  # noqa: F401
from app.intelligence.models import ComplaintEmbedding  # noqa: F401,F811
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint, IncidentEvent  # noqa: F401
from app.knowledge.models import KnowledgeChunk, KnowledgeDocument  # noqa: F401
from app.intelligence.reasoning.models import IncidentIntelligence  # noqa: F401
from app.modules.tasks.models import (  # noqa: F401
    DepartmentTask, RepairPlan, TaskDependency, TaskEvent, TaskEvidence,
)
