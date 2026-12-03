# Requirements Document

## Introduction

Spec 05 connects individual complaints into master incidents. After the advisory AI pipeline (Spec 04) finishes, a durable correlation job embeds the complaint text locally, searches nearby and semantically similar complaints with PostGIS and pgvector, scores each candidate with an explainable weighted heuristic, and either auto-groups conservative same-category matches or proposes the grouping for authorized human approval. Scores are heuristics, not probabilities. Grouping never establishes a root cause or authorizes repairs.

## Glossary

- **Incident**: A master record grouping related complaints, with a unique reference such as `INC-2026-7KQ4M2XA`.
- **Membership**: An active association of one complaint to one incident. A complaint has at most one active membership.
- **Candidate**: A scored pair of complaints with component scores, evidence, missing signals, eligibility and a decision status.
- **Dependency_Rules**: Versioned candidate relationships between infrastructure domains, for example water leakage MAY_CAUSE road damage.
- **Engine**: The correlation scoring and grouping logic.
- **Staff**: Officials, supervisors and administrators.

## Requirements

### Requirement 1: Spatial and semantic storage (REQ-R01)

**User Story:** As the platform, I want efficient spatial and semantic search in the existing database, so that correlation works without extra paid services.

#### Acceptance Criteria

1. THE migration SHALL enable PostGIS and pgvector and SHALL add a geography(Point, 4326) complaint location derived from stored coordinates with a GiST index.
2. THE system SHALL store one 384-dimension embedding per complaint and analysis version in pgvector, unique on (complaint_id, analysis_version), with the model name, the normalized text digest and the analysis version that produced it.
3. THE system SHALL embed English text locally with all-MiniLM-L6-v2, load the model lazily, and keep the original description unchanged.
4. WHEN text is Tamil and an English transcript or consented AI translation exists, THE system SHALL embed the English version; otherwise it SHALL record the embedding as missing.
5. IF coordinates or an embedding are unavailable, THEN THE system SHALL record the signal as missing and SHALL never fabricate a value.
6. WHEN a complaint is reprocessed under a new analysis version, THE system SHALL add a new embedding row for that version, SHALL retain the earlier rows, and THE Engine SHALL use only the embedding for each complaint's current analysis_version; an embedding from an earlier version SHALL be treated as missing for scoring.

### Requirement 2: Explainable scoring (REQ-R02)

**User Story:** As an official, I want to see why complaints look related, so that I can judge proposals quickly.

#### Acceptance Criteria

1. THE Engine SHALL score spatial proximity (30%), infrastructure dependency (30%), semantic similarity (25%), temporal proximity (10%) and historical patterns (5%), with weights, thresholds, radius (default 100 m) and time window configurable.
2. THE Engine SHALL return every component score in [0, 1] or as missing, the evidence for each, the list of missing signals and an overall score in [0, 1].
3. THE Engine SHALL count missing spatial, dependency, semantic and temporal signals as zero while keeping their weight, and SHALL exclude only missing history from the denominator.
4. THE Dependency_Rules SHALL be versioned, SHALL describe relationships as candidates rather than causes, and SHALL be exportable as graph edges for Phase 4.

### Requirement 3: Conservative grouping (REQ-R03)

**User Story:** As a supervisor, I want grouping that never invents links, so that unrelated problems stay separate.

#### Acceptance Criteria

1. THE Engine SHALL propose a grouping only when the pair is within the radius, the dependency score is at least the configured minimum, both complaints fall within the time window and the overall score reaches the proposal threshold.
2. THE Engine SHALL never propose a grouping from proximity alone or from text similarity alone.
3. THE Engine SHALL auto-approve only same-category pairs that meet the stricter auto-approval thresholds, where neither category is uncertain, both category classifications meet the confidence criteria in 3.9, the strong independent evidence criteria in 3.8 hold, and the new complaint has no active membership.
4. THE Engine SHALL always require human approval for cross-category pairs.
5. WHEN the related complaint already belongs to an incident, THE Engine SHALL require eligibility against at least half of the incident's active members, so that chains of weak links never merge unrelated incidents.
6. THE system SHALL prevent duplicate candidates per pair and engine version, and duplicate active memberships per complaint, with database constraints.
7. THE Engine SHALL never merge two existing incidents automatically.
8. THE Engine SHALL never auto-approve a pair on the basis of a shared AI category alone; auto-approval SHALL require the spatial, semantic and temporal scores each to be present and each to reach its auto-approval threshold.
9. THE Engine SHALL treat a category classification as unambiguous only when its top AI category confidence is at least the configured minimum (default 0.7) and its margin over the second candidate category is at least the configured minimum (default 0.2); WHEN either complaint's classification is ambiguous, or either complaint's matching category comes only from local keywords, THE Engine SHALL route the pair to human review and SHALL never auto-approve it.
10. WHEN the semantic score is missing, THE Engine SHALL propose the pair for human review only if the spatial, dependency and temporal signals independently meet the proposal criteria in 3.1, and SHALL never auto-approve it.

### Requirement 4: Incident lifecycle (REQ-R04)

**User Story:** As staff, I want auditable incident decisions, so that every grouping change can be explained.

#### Acceptance Criteria

1. THE system SHALL keep complaint references unchanged and SHALL assign each incident a unique reference.
2. THE system SHALL let authorized staff approve or reject a proposed candidate with a mandatory reason, and SHALL record the decision, actor, time and reason.
3. THE system SHALL let authorized staff merge one incident into another and split a complaint out of an incident, each with a mandatory reason, retaining membership history.
4. THE system SHALL write an incident event and an audit log entry for every approval, rejection, merge, split and automatic grouping.
5. THE system SHALL state that grouping approval does not establish a root cause or authorize a repair plan.
6. WHEN an incident is merged into another, THE system SHALL set the source incident's status to `merged` and its `merged_into_id` to the target incident, SHALL move every active membership to the target in the same transaction, and SHALL leave no active membership on the merged incident.
7. THE system SHALL exclude merged incidents from active-incident queries and lists by default, staff overview counts, the chaining guard, history-signal counts, candidate joining and background correlation, and SHALL reject merge or split requests whose source or target is already merged.

### Requirement 5: Pipeline integration and reprocessing (REQ-R05)

**User Story:** As staff, I want correlation and AI retries to run in the background safely, so that citizens never wait and failures are recoverable.

#### Acceptance Criteria

1. WHEN the AI pipeline finalizes a complaint, THE system SHALL enqueue one correlation job in the same transaction, idempotent per complaint and analysis version.
2. THE correlation job SHALL be idempotent: rerunning it SHALL not duplicate candidates, memberships or events.
3. THE system SHALL let a supervisor or administrator reprocess a complaint's failed AI steps, reusing stored evidence, keeping prior analyses, versioning new results, rejecting the request when a job is already active, rate-limiting requests and writing an audit entry.
4. THE system SHALL never create a second complaint reference when reprocessing.

### Requirement 6: Staff API and authorization (REQ-R06)

**User Story:** As a department official, I want to see only incidents relevant to my department, so that private data stays scoped.

#### Acceptance Criteria

1. THE API SHALL list incidents and candidates with pagination and filters, and SHALL return incident detail, related complaint summaries, score breakdowns and history.
2. THE API SHALL limit officials and supervisors to incidents and candidates whose domains include their department, and administrators to all.
3. THE API SHALL allow officials to decide same-category candidates of their department, and SHALL require a supervisor of an involved department or an administrator for cross-category decisions, merges, splits and reprocessing.
4. THE API SHALL never expose reporter identity, guest credentials or evidence links through incident or candidate responses, and SHALL round coordinates to about 10 m.
5. THE citizen and guest complaint view SHALL show at most the incident reference, never other complaints.
6. THE citizen tracking screen and the guest tracking screen SHALL display the incident reference returned by the authorized complaint API for that complaint only, and SHALL never display other reporters' complaints, identities, evidence or locations.

### Requirement 7: Staff screens (REQ-R07)

**User Story:** As an official, I want real incident and approval screens, so that I can act on proposals.

#### Acceptance Criteria

1. THE Web_App SHALL show real incident and approval counts (Screen 14), an incident list (15), incident detail with related complaints, distances and history (16) and an approval workspace with component scores and mandatory-reason decisions (21).
2. THE Web_App SHALL show no fabricated metrics, sensor readings or causal conclusions.

### Requirement 8: Evaluation (REQ-R08)

**User Story:** As the team, I want an honest measurement of the engine, so that we know how it compares with naive similarity.

#### Acceptance Criteria

1. THE project SHALL provide a deterministic synthetic labelled pair dataset covering related and unrelated cases, Tamil text, missing coordinates, missing embeddings, duplicate evidence and ambiguous cross-category pairs.
2. THE evaluation script SHALL report precision, recall and F1 for the Engine and a semantic-only baseline, computed from actual runs, and SHALL state that synthetic results do not represent real-world accuracy.
3. THE project SHALL verify the department-scope filters for incidents and candidates against live PostgreSQL with synthetic data, inside a rolled-back transaction or with the synthetic rows removed afterwards.
4. THE project SHALL verify concurrent grouping, the active-membership and pair uniqueness constraints and the row locks used by decisions, merges and splits against live PostgreSQL with synthetic data, inside rolled-back transactions or with the synthetic rows removed afterwards.
5. THE project SHALL record the actual outcome of each regression, evaluation and live verification run, including failures and skipped checks, and SHALL never report a check as passed unless it was run.

## Out of Scope

- RAG, knowledge graph reasoning, root cause hypotheses and cascading risk (Phase 4).
- Repair tasks and orchestration (Phase 5).
- Graph visualization and public map.