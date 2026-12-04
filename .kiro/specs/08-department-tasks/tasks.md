# Implementation Plan: Department Task Management

## Overview

Implemented together with Spec 09 in `backend/app/modules/tasks/` and `frontend/src/features/tasks/`, directly in a regular Kiro agent session (no sub-agents).

## Tasks

- [x] 1. Task records, events and migration
  - [x] 1.1 Models `DepartmentTask`, `TaskDependency`, `TaskEvent` and migration `0009`
    - _Requirements: 1.1, 1.2, 1.3_
- [x] 2. Transitions and authorization
  - [x] 2.1 Server-side transition table, row locks, blocked/unblocked recomputation, reasons
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_
  - [x] 2.2 View, act and manage scope rules; citizens and guests rejected
    - _Requirements: 3.1, 3.2, 3.3, 3.4_
  - [x] 2.3 Tests: department isolation, invalid transitions, concurrent updates (file SQLite, separate connections)
    - _Requirements: 2.2, 2.6, 3.1, 3.4_
- [x] 3. Minimal SLA indicators
  - [x] 3.1 `SLA_*` settings and computed `due_at`/`overdue` on task reads, labelled as demonstration targets
    - _Requirements: 4.1, 4.2_
- [x] 4. Screens 22 and 23
  - [x] 4.1 Task queue and task detail with actions limited to `allowed_actions`
    - _Requirements: 2.3, 3.2_

## Notes

- Escalation records and notifications for overdue tasks are deferred; SLA state is computed when requested.
- Live PostgreSQL verification of row locks for task transitions has not been run (see `docs/KIRO_USAGE.md`).
