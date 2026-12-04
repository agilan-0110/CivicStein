# Implementation Plan: Repair Orchestration and Verified Closure

## Overview

Deterministic planner and DAG validation first, then approval and task materialization, then evidence and closure, then screens. Implemented directly in a regular Kiro agent session.

## Tasks

- [x] 1. Plans and dependency DAG
  - [x] 1.1 `dag.py` step schema, NetworkX cycle check, safety rule, stages
    - _Requirements: 2.1, 2.2, 2.3, 2.4_
  - [x] 1.2 `planner.py` templates `2026.12-p1` with curated graph edge references, safety trigger, conditional repairs
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_
  - [x] 1.3 Property tests: accepted plans acyclic and safety never blocked; planner output valid and subsurface work first
    - **Property 1: DAG validation**
    - **Property 2: Safety never blocked**
    - _Requirements: 2.1, 2.2_
- [x] 2. Versioning and approval
  - [x] 2.1 Propose, revise (new version), approve with one-approved-plan index, task creation, complaint timeline update
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
- [x] 3. Repair evidence
  - [x] 3.1 `task_evidence` uploads with existing photo validation, complaint evidence reuse for before phase, signed URLs, evidence exception
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_
- [x] 4. Closure gate
  - [x] 4.1 Closure check and close with audit, `closed` incident status, complaints set to `resolved`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
  - [x] 4.2 End-to-end SQLite test of the synthetic leak, road damage and waterlogging incident
    - _Requirements: 3.3, 4.4, 5.1, 5.3, 5.4_
- [x] 5. Screens 24, 25 and 26
  - [x] 5.1 Repair plan page with React Flow dependency graph, field evidence capture in task detail, closure page
    - _Requirements: 1.5, 2.3, 4.1, 5.2_
- [x] 6. Live verification
  - [x] 6.1 Apply `0009` to Supabase (user) and run `verify_migration.py --live` (14/14 checks pass)
  - [x] 6.2 Browser walk-through of the staff repair flow (Playwright: propose, approve, inspection, fake-camera before/after upload with GPS, independent verification; 4/4 pass)
  - [x] 6.3 Live PostgreSQL races for plan approval, task transition and closure (`tests/test_repair_live.py`, 1 passed)
  - [x] 6.4 Supervisor correction of departments before approval (`POST /repair-plans` with `departments` and a reason; audited)

## Notes

- Changing an approved plan is deferred; a second approval returns 409.
- AI image comparison of before and after photos is not implemented (optional, advisory).
