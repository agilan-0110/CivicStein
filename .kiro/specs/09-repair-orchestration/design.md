# Design Document: Repair Orchestration and Verified Closure (Specs 08 and 09)

## Overview

Phase 5 adds `app/modules/tasks/` (plans, tasks, dependencies, evidence, closure) as one module because plan approval, task transitions and closure share one dependency graph and one lock order. Specs 08 and 09 share this design.

Flow: intelligence (Spec 07) → `POST /incidents/{ref}/repair-plans` builds a deterministic proposal → staff may `PUT` an adjusted version → a supervisor approves → tasks and dependencies are created in one transaction → departments run their tasks → supervisors verify → `POST /incidents/{ref}/close` passes the Closure_Gate.

## Decisions

| Topic | Decision | Reason |
|---|---|---|
| Plan steps | Stored as JSONB on `repair_plans`; materialized into `department_tasks` only at approval | Editing before approval never creates live tasks |
| Plan generator | Deterministic templates `2026.12-p1` keyed by domain; graph REQUIRES/MITIGATES edges attach source references; no LLM | Repair instructions must be source-backed and reviewable |
| DAG | NetworkX `DiGraph`, `is_directed_acyclic_graph`, longest-path stages | Already a dependency; small graphs |
| One approved plan | Partial unique index `incident_id WHERE status = 'approved'`; row lock on plan | Prevents duplicate and concurrent approval; changing an approved plan is deferred |
| Blocked status | Stored, recomputed when a prerequisite completes or is cancelled as not required | Queue filters and explanations stay simple |
| Conditional repair | Mandatory tasks flagged `conditional`; inspection may show the repair is not needed, then a supervisor cancels it as `not_required` | Cancellation is explicit, audited and listed at closure |
| Repair evidence | New `task_evidence` table, not the complaint `evidence` table | Complaint evidence keeps `complaint_id NOT NULL`; Phase 2 queries are unchanged |
| Incident closure | `incidents.status` gains `closed`; closed incidents are excluded by the existing `status = 'open'` filters | Reuses the merged-incident exclusion path |
| Complaint timeline | Complaint status `in_repair` at approval, `resolved` at closure, with history notes | Citizens see progress without internal data |
| SLA | Computed on read from priority band and settings; no scheduler | Free tier sleeps; no false promise of continuous checks |

## Data model (migration `0009`)

- `repair_plans`: id, incident_id, version, status (`proposed`, `superseded`, `approved`, `rejected`), rules_version, intelligence_version, steps JSONB, cross_department, created_by_user_id, approved_by_user_id, approved_at, approval_reason, created_at. Unique (incident_id, version); partial unique approved per incident.
- `department_tasks`: id, reference, incident_id, plan_id, step_key, department_id, title, description, task_type, priority_band, mandatory, safety, conditional, status, assigned_to_user_id, requires_before, requires_after, evidence_exception_reason, evidence_exception_by_user_id, cancellation_kind (`not_required`, `invalid`), status_reason, verified_by_user_id, notes, timestamps. Unique (plan_id, step_key).
- `task_dependencies`: task_id, depends_on_task_id, kind (`mandatory`, `advisory`); unique pair; check not self.
- `task_events`: task_id, event_type, from_status, to_status, actor_user_id, reason, detail JSONB, created_at.
- `task_evidence`: task_id, phase, storage_path (nullable when `source_evidence_id` references complaint evidence), content_type, size_bytes, sha256, perceptual_hash, width, height, latitude, longitude, gps_accuracy_m, captured_at, notes, uploaded_by_user_id, created_at.
- `incidents`: `closed` status; closed_at, closed_by_user_id, closure_reason, public_notice, public_notice_updated_at. Consistency checks keep `merged` tied to `merged_into_id`.

## Transitions

```
pending ──assign──▶ assigned ──acknowledge──▶ acknowledged ──start──▶ in_progress ──submit──▶ awaiting_verification
blocked ─(prerequisites satisfied)─▶ pending/assigned        awaiting_verification ──verify──▶ completed
pending ──acknowledge──▶ acknowledged                         awaiting_verification ──reject──▶ rejected ──start──▶ in_progress
any non-terminal ──cancel (supervisor, reason, kind)──▶ cancelled
```

`start` re-checks mandatory prerequisites. `submit` checks evidence requirements. `verify`/`reject` need a supervisor of the owning department or an administrator, and the verifier must not be the user who submitted, unless an administrator.

## Lock order

Incident row, then plan row, then task rows ordered by id. Transitions lock one task, then dependents ordered by id.

## API (`/api/v1`)

| Method and path | Purpose |
|---|---|
| GET `/tasks` | Queue: own department (admins all), filters status, incident, assigned_to_me |
| GET `/tasks/{ref}` | Detail with dependencies, blocked explanation, evidence list, events, SLA |
| POST `/tasks/{ref}/assign` | `{assignee_id, reason?}` |
| POST `/tasks/{ref}/acknowledge`, `/start`, `/submit` | `{note?}` |
| POST `/tasks/{ref}/verify`, `/reject`, `/cancel` | reason required; cancel takes `kind` |
| POST `/tasks/{ref}/evidence` | multipart photo + phase + GPS + notes, or `source_evidence_id` |
| GET `/tasks/{ref}/evidence/{id}/url` | signed URL |
| POST `/tasks/{ref}/evidence-exception` | supervisor, reason |
| GET `/tasks/assignees` | active staff of a department (supervisor/admin) |
| GET/POST `/incidents/{ref}/repair-plans` | list versions / propose |
| PUT `/incidents/{ref}/repair-plans/{version}` | adjusted steps → new version |
| POST `/incidents/{ref}/repair-plans/{version}/approve` | reason required |
| GET `/incidents/{ref}/repair-graph` | approved plan tasks as DAG with stages and blocked state |
| GET `/incidents/{ref}/closure-check`, POST `/incidents/{ref}/close` | Closure_Gate |
| PUT `/incidents/{ref}/public-notice` | Spec 10 |

## Correctness properties

1. **DAG validation:** any accepted plan's dependency graph is acyclic; any plan with a cycle is rejected.
2. **Safety never blocked:** no accepted plan has a safety step with a mandatory dependency on a non-safety step.
3. **Blocked iff unmet:** after any sequence of transitions, a non-terminal task is blocked exactly when one of its mandatory prerequisites is neither completed nor cancelled as not required.
4. **Closure gate:** close succeeds only if every mandatory task is completed or cancelled as not required and none is active.

## Testing

Example tests for authorization, transitions, evidence, closure and public privacy; Hypothesis tests for properties 1 to 3; a SQLite end-to-end scenario for the synthetic leak, road damage and waterlogging incident.
