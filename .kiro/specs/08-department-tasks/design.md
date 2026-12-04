# Design Document: Department Task Management

Specs 08 and 09 share one module (`backend/app/modules/tasks/`) and one design: see `.kiro/specs/09-repair-orchestration/design.md` for the data model, transition diagram, lock order, API table and correctness properties.

Spec 08 specifics:

- References: `TSK-YYYY-XXXXXXXX`, secure random, retried on collision, like incident references.
- Scope: `TaskScope` reuses `StaffScope` from incidents. View: owning department, incident domains in scope, or admin. Act: owning department (official or supervisor). Manage (assign, verify, reject, cancel, evidence exception): supervisor of the owning department or admin.
- SLA (Requirement 4): settings `SLA_RESPONSE_MINUTES_{CRITICAL,HIGH,MODERATE,LOW}` and `SLA_RESOLUTION_HOURS_{...}` with the illustrative defaults from the ai-intelligence steering (15 min/24 h, 2 h/24 h, 24 h/72 h, 48 h/168 h). Response is due until acknowledgement, resolution until completion. Computed on read; no escalation records are stored (deferred).
- Frontend Screens 22 (queue) and 23 (detail) live in `frontend/src/features/tasks/`.
