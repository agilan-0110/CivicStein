# Requirements Document

## Introduction

Spec 08 adds persistent department tasks linked to master incidents. Tasks are created only when an authorized human approves a repair plan (Spec 09). Each task belongs to one department, follows controlled status transitions enforced server-side, and keeps an append-only history. Department scope and role rules extend the Spec 05 incident rules. Citizens and guests never reach task endpoints.

## Glossary

- **Task**: A unit of department work with a reference such as `TSK-2026-7KQ4M2XA`, linked to one incident and one approved plan.
- **Task_Event**: An append-only record of a task transition, assignment, evidence or verification decision with actor and reason.
- **Owning_Department**: The department responsible for a task.
- **Staff**: Officials, supervisors and administrators.

## Requirements

### Requirement 1: Task records (REQ-T01)

**User Story:** As a department official, I want each repair activity recorded as a task, so that responsibility and progress are explicit.

#### Acceptance Criteria

1. THE system SHALL store each Task with a unique readable reference, parent incident, approved plan, Owning_Department, title, description, task type (`inspection`, `safety`, `repair`, `verification`), priority band, mandatory flag, safety flag, status, optional assignee, evidence requirements and the created, assigned, acknowledged, started, submitted and completed timestamps in UTC.
2. THE system SHALL record a Task_Event for every status change, assignment, evidence upload, evidence exception and verification decision, with actor, from-status, to-status and reason.
3. THE system SHALL never delete Tasks or Task_Events through the API.

### Requirement 2: Controlled transitions (REQ-T02)

**User Story:** As a supervisor, I want task status changes to follow a fixed workflow, so that work cannot skip mandatory steps.

#### Acceptance Criteria

1. THE system SHALL allow only these transitions: pending or blocked to assigned (assignment keeps blocked); pending or assigned to acknowledged; acknowledged to in_progress; in_progress to awaiting_verification; awaiting_verification to completed or rejected; rejected to in_progress; and any non-terminal status to cancelled.
2. IF a requested transition is not allowed from the current status, THEN THE system SHALL return 409 and change nothing.
3. WHILE a mandatory dependency of a Task is unsatisfied, THE Task SHALL be `blocked` and SHALL NOT start; THE system SHALL return the unsatisfied prerequisites as the explanation.
4. WHEN a prerequisite becomes satisfied, THE system SHALL move each dependent Task from blocked to pending (or assigned if it has an assignee) in the same transaction.
5. THE system SHALL require a reason of 1 to 500 characters for rejection, cancellation and evidence exceptions.
6. WHEN two requests change the same Task concurrently, THE system SHALL serialize them with a row lock so that exactly one succeeds and the other receives 409.

### Requirement 3: Authorization (REQ-T03)

**User Story:** As a department head, I want staff to act only on their own department's work, so that departments stay isolated.

#### Acceptance Criteria

1. THE system SHALL let Staff view a Task when it belongs to their department, when its incident's domains include their department, or when they are administrators; otherwise THE system SHALL return 404.
2. THE system SHALL let officials and supervisors of the Owning_Department acknowledge, start and submit Tasks; administrators may act on any Task.
3. THE system SHALL let only supervisors of the Owning_Department or administrators assign, verify, reject and cancel Tasks, and SHALL let them assign only active staff of the Owning_Department.
4. THE system SHALL reject citizens and guest credentials on every task endpoint (401 or 403) and SHALL ignore body fields such as role, department or actor identifiers.

### Requirement 4: Minimal SLA indicators (REQ-T04)

**User Story:** As a supervisor, I want overdue tasks flagged, so that delays are visible.

#### Acceptance Criteria

1. THE system SHALL compute a demonstration response target and resolution target from each Task's priority band using configurable settings, and SHALL report `due_at` and `overdue` on task reads.
2. THE system SHALL label these targets as demonstration targets, not official municipal commitments, and SHALL compute them on request rather than through a background scheduler.
