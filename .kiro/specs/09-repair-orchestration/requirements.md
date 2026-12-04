# Requirements Document

## Introduction

Spec 09 turns incident intelligence into a proposed repair plan, requires human approval before any task exists, enforces a dependency DAG between tasks, collects repair evidence, and gates incident closure on verified completion. AI hypotheses are never treated as confirmed diagnoses, and AI output never authorizes physical repair.

## Glossary

- **Repair_Plan**: A versioned set of proposed steps for one incident, built from deterministic templates (rules version `2026.12-p1`).
- **Step**: One proposed task in a plan with a key, department, type, mandatory flag, safety flag, conditional flag, evidence requirements, dependencies and source references.
- **Dependency**: A directed edge from a prerequisite step to a dependent step, `mandatory` or `advisory`.
- **Closure_Gate**: The set of server-side checks that must pass before an incident is closed.

## Requirements

### Requirement 1: Proposed plan (REQ-P01)

**User Story:** As a supervisor, I want a proposed plan drawn from the incident's evidence, so that coordinated repair starts from a reviewed baseline.

#### Acceptance Criteria

1. WHEN Staff request a proposal, THE system SHALL build Steps from the incident domains, the latest finished intelligence result (if any) and curated graph REQUIRES and MITIGATES relationships, using deterministic templates and no LLM call.
2. THE Repair_Plan SHALL separate observed problems, inspections, conditional repair actions, safety interventions and verification Steps, and SHALL label repair Steps as conditional on inspection findings.
3. THE system SHALL attach the curated graph edge id, source id and page to a Step when the corresponding inspection or repair action node exists in the graph, and SHALL never invent references.
4. WHEN the latest intelligence has a safety override, a critical risk, or the incident involves water with electricity or streetlights, THE system SHALL add a mandatory electrical safety assessment Step with no dependencies.
5. THE system SHALL state that the plan is a proposal, that hypotheses are unverified, and that approval is required before work starts.

### Requirement 2: Dependency DAG (REQ-P02)

**User Story:** As a supervisor, I want dependencies validated, so that the plan is executable.

#### Acceptance Criteria

1. THE system SHALL reject a plan whose dependencies form a cycle, reference unknown steps, depend on themselves, or have duplicate step keys (422 with the problem).
2. THE system SHALL reject a plan in which a safety Step has a mandatory dependency on a non-safety Step, so urgent safety work is never blocked by routine repair.
3. THE system SHALL report each Step's stage (longest mandatory-or-advisory prerequisite chain) so independent Steps can run in parallel.
4. Advisory dependencies SHALL never block a Task; mandatory dependencies SHALL block until the prerequisite is completed or cancelled as not required by a supervisor.

### Requirement 3: Plan versioning and approval (REQ-P03)

**User Story:** As a supervisor, I want to adjust and then approve a plan with an audit trail, so that physical work is human-authorized.

#### Acceptance Criteria

1. WHEN Staff adjust a proposed plan, THE system SHALL validate it and store it as a new version, marking the previous proposed version superseded.
2. THE system SHALL let only a supervisor of a department involved in the plan, or an administrator, approve; cross-department plans SHALL always require this explicit approval.
3. WHEN a plan is approved, THE system SHALL, in one transaction, record approver, timestamp, reason and version, create all Tasks and dependencies, set initial blocked or pending status, write incident and audit events, and update member complaint timelines.
4. THE system SHALL allow at most one approved plan per incident and SHALL return 409 for a second or concurrent approval.
5. THE system SHALL reject proposal and approval for merged or closed incidents (409).

### Requirement 4: Repair evidence (REQ-P04)

**User Story:** As a field official, I want to attach before, during and after photos with location, so that repair work is documented.

#### Acceptance Criteria

1. THE system SHALL accept repair photos for a Task with phase (`before`, `during`, `after`), capture time, GPS and accuracy and notes, validated with the existing photo rules (content sniffing, size, pixel limit, SHA256, perceptual hash), stored at a random path in the private evidence bucket.
2. THE system SHALL allow `before` evidence to reference an existing evidence item of a complaint in the same incident instead of a new upload.
3. THE system SHALL issue short-lived signed URLs only to Staff who can view the Task.
4. IF a Task requires after evidence, THEN THE system SHALL reject submission for verification without it unless a supervisor recorded a safety evidence exception with a reason.
5. THE system SHALL state that photos, GPS and AI comparison are not proof that a repair is technically complete.

### Requirement 5: Closure gate (REQ-P05)

**User Story:** As a supervisor, I want closure blocked until work is verified, so that incidents are not closed prematurely.

#### Acceptance Criteria

1. THE system SHALL close an incident only when an approved plan exists, every mandatory Task is completed or cancelled as not required by a supervisor, no Task is awaiting verification or in progress, required evidence exists or has an approved exception, and a supervisor of an involved department or an administrator approves with a reason.
2. THE system SHALL provide a read-only closure check listing every gate with pass or fail and the blocking tasks.
3. WHEN an incident closes, THE system SHALL set status `closed` with actor, time and reason, write incident and audit events, set member complaints to `resolved` with a public-safe timeline note, and keep complaint references and guest credentials unchanged.
4. THE system SHALL list mandatory Tasks cancelled as not required in the closure record so cancellation never silently bypasses a gate.
5. Closed incidents SHALL be excluded from active-incident queries, correlation joins and intelligence jobs, like merged incidents.
