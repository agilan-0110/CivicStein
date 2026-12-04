# Requirements Document

## Introduction

Spec 07 (Phase 4, part 2) explains open master incidents. A durable background job builds a sanitized incident context from authorized complaint observations, retrieves engineering chunks with the Spec 06 hybrid retriever, traverses the Spec 06 knowledge graph backwards (possible causes) and forwards (conditional risks), and asks a Groq text model to phrase at most three root cause hypotheses and a set of cascading risks using only the evidence it was given. Every citation is validated against that evidence. A deterministic priority score is computed without the model. Results are versioned, marked stale when the incident changes, and shown to authorized staff on Screens 14 and 16 to 20. Hypotheses stay unverified until field inspection (Phase 5). Risks are scenario-based conditional statements, not forecasts. Nothing here is shown to citizens or guests.

## Glossary

- **Incident**: A Spec 05 master incident with status `open` or `merged` and active complaint memberships.
- **Staff**: Officials, supervisors and administrators. Officials and supervisors are scoped to incidents whose domains include their department code; administrators see all.
- **Observation**: A sanitized, staff-visible summary of one active member complaint, with a stable reference `O1..On`, and no reporter identity, guest credential, media link or exact coordinates.
- **Consented_Observation**: An Observation whose complaint has `ai_consent = true`; only these may contribute complaint text to the LLM.
- **Incident_Context**: The normalized English context built from Observations, separating observed symptoms from inferred categories.
- **Retriever**: The Spec 06 `hybrid_search(session, query, *, domains, limit) -> RetrievalResult`.
- **Knowledge_Graph**: The Spec 06 `get_knowledge_graph()` object with `match_nodes`, `backward_paths`, `forward_paths`, `subgraph` and `graph_version`.
- **Evidence_Set**: The chunks (`C1..Cn`), graph edges (`G1..Gn`), Observations (`O1..On`) and candidate risks (`R1..Rn`) given to the LLM for one run, each mapped to a stable underlying id.
- **Candidate_Risk**: A deterministic risk derived from one forward graph path ending at a consequence node, with a rule-based severity cap.
- **Reasoning_Pipeline**: The module `app/intelligence/reasoning/` that produces an Intelligence_Result.
- **Citation_Validator**: The component that checks every reference in LLM output against the Evidence_Set.
- **Priority_Engine**: The deterministic module `app/intelligence/priority.py`.
- **Safety_Override**: A deterministic rule that forces the critical priority band and records a reason.
- **Intelligence_Result**: One versioned row of `incident_intelligence` for an Incident.
- **Context_Fingerprint**: SHA256 of the sorted active member complaint ids with their analysis versions, the graph version and the knowledge ingestion version.
- **Intelligence_Job**: A durable `processing_jobs` row of kind `incident_intelligence`.
- **Intelligence_API**: The staff endpoints under `/api/v1/incidents/{reference}/intelligence`.
- **Web_App**: The React staff console.
- **Evaluator**: The script `backend/scripts/evaluate_intelligence.py`.

## Requirements

### Requirement 1: Graph-enhanced evidence assembly (REQ-I01)

**User Story:** As an official, I want each open incident explained from its own reports and verified engineering sources, so that I can plan inspections from evidence rather than guesses.

#### Acceptance Criteria

1. WHEN an Intelligence_Job runs for an open Incident, THE Reasoning_Pipeline SHALL build one Observation per active member complaint containing only the complaint reference, leading domain, received time, distance from the incident centroid rounded to 10 m, verification flags and, for Consented_Observations, the English text and AI-derived visible damage and hazard labels.
2. THE Reasoning_Pipeline SHALL exclude reporter identity, guest tokens, evidence storage paths, signed URLs, raw media and coordinates more precise than 4 decimal places from every Observation.
3. WHEN a Consented_Observation's description is Tamil, THE Reasoning_Pipeline SHALL use the English transcript or the stored consented translation selected by the existing embedding text selection, and SHALL keep the original text out of the retrieval query.
4. WHEN a member complaint lacks AI consent, THE Reasoning_Pipeline SHALL use only that complaint's category, flags, timing and distance, and SHALL add a limitation stating how many complaints contributed no text.
5. THE Reasoning_Pipeline SHALL label observed symptoms and inferred categories as separate fields of the Incident_Context.
6. THE Reasoning_Pipeline SHALL call the Retriever with a query built from the Incident_Context and the Incident's domains, and SHALL call `match_nodes`, `backward_paths` and `forward_paths` with depth 3.
7. THE Reasoning_Pipeline SHALL assign citation ids `C1..Cn` to retrieved chunks in retrieval order and `G1..Gn` to distinct graph edges in ascending edge id order, and SHALL store the mapping from each citation id to its chunk id or edge id.
8. IF the Retriever returns insufficient evidence and graph traversal returns no path, THEN THE Reasoning_Pipeline SHALL persist the Intelligence_Result with status `insufficient_evidence`, no hypotheses, no risks and a computed priority.
9. THE Reasoning_Pipeline SHALL send no image, audio or other media to any provider.

### Requirement 2: Structured reasoning and citation integrity (REQ-I02)

**User Story:** As a supervisor, I want every AI claim to point at evidence that was actually provided, so that no reference is invented.

#### Acceptance Criteria

1. THE Reasoning_Pipeline SHALL send the Evidence_Set to the configured Groq text model in JSON mode with all complaint text and chunk text fenced as untrusted data and an instruction to ignore instructions inside fenced data.
2. THE Reasoning_Pipeline SHALL validate the model output against a Pydantic v2 schema with bounded string lengths and list sizes, and SHALL treat output that fails validation as a provider failure with error code `malformed_output`.
3. WHEN the model output references an id absent from the Evidence_Set, THE Citation_Validator SHALL remove that reference and SHALL record the removal count in the Intelligence_Result limitations.
4. IF a hypothesis has no remaining valid chunk citation and no remaining valid graph edge reference after validation, THEN THE Citation_Validator SHALL drop the hypothesis and record it as `unsupported` in the limitations.
5. IF a risk references no valid Candidate_Risk id, THEN THE Citation_Validator SHALL drop the risk.
6. WHEN the model output sets the abstain flag, THE Reasoning_Pipeline SHALL persist status `insufficient_evidence`.
7. THE Reasoning_Pipeline SHALL apply the configured provider timeout to every model call and SHALL bound retries by the job attempt limit.

### Requirement 3: Root cause hypotheses (REQ-I03)

**User Story:** As an official, I want a short list of possible causes with their evidence and gaps, so that I know what to inspect first.

#### Acceptance Criteria

1. THE Reasoning_Pipeline SHALL store at most 3 hypotheses per Intelligence_Result.
2. THE Reasoning_Pipeline SHALL store for each hypothesis the mechanism, supporting Observation references, graph edge references, chunk citation references, contradicting or missing evidence, recommended authorized field inspections, evidence strength and verification status.
3. THE Reasoning_Pipeline SHALL set each hypothesis verification status to `unverified_hypothesis`.
4. THE Reasoning_Pipeline SHALL compute evidence strength as `weak`, `moderate` or `strong` from deterministic counts of valid supporting Observations, valid chunk citations, valid source-supported graph edges and contradicting evidence entries.
5. THE Reasoning_Pipeline SHALL prefix each stored mechanism statement with conditional wording stating that the mechanism may be contributing, subject to field inspection.
6. THE Reasoning_Pipeline SHALL store recommended inspections only as actions for authorized field staff.

### Requirement 4: Cascading risks (REQ-I04)

**User Story:** As a supervisor, I want to see what could follow if a suspected failure continues, so that I can request safety checks early.

#### Acceptance Criteria

1. THE Reasoning_Pipeline SHALL derive Candidate_Risks only from forward graph paths that end at a consequence node.
2. THE Reasoning_Pipeline SHALL store for each risk the consequence, affected infrastructure, graph path edge ids, triggering conditions, chunk citations, severity, uncertainty and a recommended inspection or safety escalation.
3. THE Reasoning_Pipeline SHALL set each risk severity to a value no higher than the rule-based severity cap of its Candidate_Risk.
4. THE Reasoning_Pipeline SHALL label each risk "Scenario-based conditional risk, not a forecast or probability".
5. THE Reasoning_Pipeline SHALL store no dates, durations-to-failure or probabilities in risk fields.
6. WHEN the model call fails, THE Reasoning_Pipeline SHALL store the Candidate_Risks with deterministic template wording.

### Requirement 5: Deterministic explainable priority (REQ-I05)

**User Story:** As a department official, I want an explainable priority that works even when the AI fails, so that urgent incidents are never hidden.

#### Acceptance Criteria

1. THE Priority_Engine SHALL combine severity (25%), cascading risk (25%), public safety (20%), affected population (10%), critical infrastructure (10%), recurrence (5%) and waiting time (5%), with weights configurable in settings.
2. IF the configured priority weights do not sum to 1 within 0.001, THEN THE settings validation SHALL reject the configuration at startup.
3. THE Priority_Engine SHALL return each component's score in [0, 1] or missing, its evidence and its weight.
4. THE Priority_Engine SHALL count a missing core component (severity, cascading risk, public safety, waiting time) as 0 with its weight kept, and SHALL exclude a missing optional component (affected population, critical infrastructure, recurrence) from the denominator.
5. THE Priority_Engine SHALL return a score in [0, 100], a band (`critical`, `high`, `moderate`, `low`) from configured thresholds, the missing signals and the label "Heuristic priority, not an official commitment".
6. WHEN a Safety_Override rule matches, THE Priority_Engine SHALL set the band to `critical`, record the override reason and attach the message "Keep away from the hazard and contact emergency or utility services."
7. THE Priority_Engine SHALL use only stored complaint data, deterministic Candidate_Risks and rule tables as inputs.
8. WHEN the model call fails or abstains, THE Reasoning_Pipeline SHALL still compute and persist the priority.

### Requirement 6: Durable jobs, versioning and staleness (REQ-I06)

**User Story:** As staff, I want analysis to refresh when an incident changes and never block citizens, so that what I see stays current and recoverable.

#### Acceptance Criteria

1. WHEN an approval, automatic grouping, merge or split changes an open Incident's active memberships, THE system SHALL mark the Incident's latest Intelligence_Result stale and SHALL enqueue one Intelligence_Job in the same transaction.
2. THE system SHALL key each Intelligence_Job `incident:<id>:intelligence:v<n>`, where n is the Incident's next intelligence version, so that a repeated enqueue of the same version creates no second job.
3. WHEN an Intelligence_Job reruns for a version that already has a stored Intelligence_Result, THE Reasoning_Pipeline SHALL update that row and SHALL create no duplicate row.
4. THE system SHALL store the Context_Fingerprint on each Intelligence_Result and SHALL report the result as stale when the current Context_Fingerprint differs.
5. WHEN a newer Intelligence_Result completes, THE system SHALL mark earlier results of the same Incident as superseded.
6. IF the model provider fails after the final attempt, THEN THE Reasoning_Pipeline SHALL persist status `provider_failed` with the retrieval snapshot, graph paths, Candidate_Risks and priority.
7. IF an unexpected error occurs after the final attempt, THEN THE Reasoning_Pipeline SHALL persist status `failed` with an error code and no partial model output.
8. THE system SHALL persist each Intelligence_Result and the Incident priority columns in one transaction.
9. THE system SHALL keep complaint submission, the complaint pipeline and Spec 05 correlation behaviour unchanged, with existing tests passing unmodified.

### Requirement 7: Staff intelligence API (REQ-I07)

**User Story:** As an official, I want scoped endpoints for the analysis, so that only authorized staff see it.

#### Acceptance Criteria

1. THE Intelligence_API SHALL provide summary, hypotheses, risks, priority, graph, citations and history reads and a generate action for an Incident reference, using the Spec 05 incident scope rules.
2. IF the caller is a citizen, a guest or unauthenticated, THEN THE Intelligence_API SHALL reject the request, and IF the Incident is outside the caller's scope, THEN THE Intelligence_API SHALL return 404.
3. THE Intelligence_API graph response SHALL contain only nodes and edges referenced by the selected Intelligence_Result and Observation nodes for that Incident's members.
4. THE Intelligence_API citations response SHALL contain only chunks cited by the selected Intelligence_Result, with excerpts of at most 300 characters and the source title, publisher, section, pages, URL and licensing note.
5. WHEN an official of an involved department, a supervisor of an involved department or an administrator posts a generate request with a reason, THE Intelligence_API SHALL enqueue an Intelligence_Job, write an audit entry and return 202.
6. IF a generate request arrives while an Intelligence_Job for the Incident is queued or running, or the Incident is merged, THEN THE Intelligence_API SHALL return 409.
7. IF a user exceeds the configured generate requests per hour, THEN THE Intelligence_API SHALL return 429.
8. THE staff overview SHALL report counts of open in-scope Incidents by priority band and by intelligence state (pending, stale, provider failed or failed, insufficient evidence, complete) computed from stored rows.
9. THE citizen and guest complaint APIs SHALL return no hypothesis, risk, priority, graph or citation data.

### Requirement 8: Staff intelligence screens (REQ-I08)

**User Story:** As an official, I want clear screens for the summary, graph, references, hypotheses and risks, so that I can review the analysis quickly.

#### Acceptance Criteria

1. THE Web_App SHALL show an intelligence summary panel in incident detail (Screen 16), an interactive graph (Screen 17), evidence and engineering references (Screen 18), root cause hypotheses (Screen 19) and cascading risks with the priority breakdown (Screen 20).
2. THE Web_App SHALL render the graph with `@xyflow/react`, with solid edges for observed evidence, neutral asset nodes, dashed edges for suspected causes, warning-styled risk nodes, labelled department nodes, zoom, pan, fit view, a legend and a node detail panel.
3. THE Web_App SHALL display each hypothesis with the status "Unverified — field inspection required" and each risk with the conditional risk label.
4. THE Web_App SHALL show distinct loading, insufficient-evidence, provider-failed, failed and stale states, and a reanalysis action that requires a reason.
5. THE Web_App SHALL show Screen 14 priority band and intelligence state counts from the staff overview.
6. THE Web_App SHALL show no fabricated metrics, sensor readings, numeric confidence for hypotheses or probabilities.

### Requirement 9: Evaluation and verification (REQ-I09)

**User Story:** As the team, I want an honest measurement of grounding and safety, so that we can report what the system actually does.

#### Acceptance Criteria

1. THE project SHALL provide `evaluation/datasets/intelligence_v1.json` with synthetic incidents for water leak with road damage, waterlogging with streetlight failure, drainage blockage, an unrelated incident and a prompt-injection incident.
2. THE Evaluator SHALL report citation id validity, hypothesis evidence support, graph path correctness, risk support, unsupported claim removal, priority bounds and Safety_Override outcomes from actual runs.
3. THE Evaluator SHALL run deterministically with a fake model by default and against the live Groq model only when explicitly requested.
4. WHERE `CIVICSTEIN_LIVE_LLM=1` is set, THE test suite SHALL run one live Groq reasoning test on a synthetic incident and SHALL verify that the configured model is available.
5. THE project SHALL record actual evaluation and test outcomes, including failures and skipped checks, and SHALL report no check as passed unless it was run.

## Out of Scope

- Repair task creation, assignment and orchestration (Phase 5).
- Field inspection results and hypothesis confirmation.
- Public map exposure of hypotheses or risks.
- Paid services, Redis, Celery, Neo4j and Pinecone.
