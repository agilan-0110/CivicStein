# Requirements Document

## Introduction

Spec 03 lets registered citizens and anonymous guests report infrastructure problems in Roads, Water Supply, Drainage, Streetlights and Electricity without choosing a department. A report carries a text or voice description in English or Tamil, live camera evidence, device GPS with accuracy and capture time, an optional landmark, and an optional citizen-selected location. Safety exceptions allow a report without a photo or GPS when capture is unsafe or unavailable. Every report gets a unique reference immediately after durable storage. Guests receive a private tracking credential once. Evidence is stored in a private Supabase Storage bucket and served only through short-lived signed URLs after authorization.

AI processing is Spec 04. This spec queues it but never waits for it.

## Glossary

- **Complaint**: One citizen or guest report.
- **Reference**: Human-readable unique complaint identifier, for example `CS-2026-7KQ4M2XA`. A Reference alone grants no access.
- **Tracking_Credential**: 256-bit random secret issued once to a guest for one Complaint, stored only as a digest bound to that Complaint.
- **Evidence**: A stored photo or audio object that belongs to exactly one Complaint.
- **Evidence_Store**: Private Supabase Storage bucket `complaint-evidence`.
- **Safety_Exception**: Citizen declaration that photo or GPS capture is unsafe or unavailable, with a reason.
- **Status_History**: Append-only list of Complaint status transitions.
- **Processing_Job**: Durable PostgreSQL row that schedules asynchronous AI processing.
- **Reporting_API**: Endpoints under `/api/v1/complaints`.

## Requirements

### Requirement 1: Submit a complaint (REQ-C01)

**User Story:** As a citizen or guest, I want to report an issue quickly with evidence, so that the city can act without me knowing the responsible department.

#### Acceptance Criteria

1. THE Reporting_API SHALL accept a multipart submission containing a description text, an optional audio recording, an optional photo, GPS latitude, longitude and accuracy, capture time, an optional landmark, a location source, an AI-processing consent flag and an optional Safety_Exception reason.
2. THE Reporting_API SHALL NOT require or accept a department from the citizen.
3. THE Reporting_API SHALL require at least a description text or an audio recording.
4. WHEN no photo or no GPS position is supplied, THE Reporting_API SHALL require a Safety_Exception reason and SHALL accept the Complaint.
5. WHEN the citizen selects a location different from the device position, THE Reporting_API SHALL store both the selected incident location and the device position, and SHALL mark the location source as `manual`.
6. THE Reporting_API SHALL validate latitude in [-90, 90], longitude in [-180, 180] and a non-negative accuracy, and SHALL record server receipt time separately from capture time.
7. WHEN the submission is durably stored, THE Reporting_API SHALL respond 202 with the Reference, status `submitted` and, for guests only, the Tracking_Credential.
8. THE Reporting_API SHALL create a Status_History entry and a queued Processing_Job in the same transaction as the Complaint.
9. IF an authenticated caller is not a citizen, THEN THE Reporting_API SHALL reject the submission with 403.
10. THE Reporting_API SHALL rate-limit guest submissions per client IP and SHALL return 429 with `Retry-After` when the limit is exceeded.

### Requirement 2: Guest tracking credential (REQ-C02)

**User Story:** As a guest, I want a private credential for my report, so that only I can follow it.

#### Acceptance Criteria

1. THE Reporting_API SHALL generate the Tracking_Credential with at least 256 bits of cryptographically secure randomness.
2. THE Reporting_API SHALL store only a digest of the Tracking_Credential bound to the Complaint identifier, and SHALL return the raw credential only in the submission response.
3. THE Reporting_API SHALL accept the Tracking_Credential only in the `Authorization: Guest <credential>` header, never in a URL, and SHALL never log it.
4. IF a Tracking_Credential is missing, wrong or belongs to another Complaint, THEN THE Reporting_API SHALL respond 404 so that existence is not disclosed.

### Requirement 3: Complaint access control (REQ-C03)

**User Story:** As a citizen, I want my reports to be private, so that other people cannot read my evidence or location.

#### Acceptance Criteria

1. THE Reporting_API SHALL return Complaint details only to the owning citizen or to the holder of the matching Tracking_Credential.
2. IF any other caller requests a Complaint or its Evidence, THEN THE Reporting_API SHALL respond 404.
3. THE Reporting_API SHALL list a citizen's own Complaints newest first with pagination.
4. THE Reporting_API SHALL issue Evidence signed URLs valid for at most 5 minutes, only after the same authorization check.

### Requirement 4: Evidence validation and storage (REQ-C04)

**User Story:** As the platform, I want only genuine, bounded media files stored privately, so that storage cannot be abused and evidence stays confidential.

#### Acceptance Criteria

1. THE Reporting_API SHALL accept photos up to 8 MB in JPEG, PNG or WebP and audio up to 10 MB in WebM, Ogg, MP4/M4A, MPEG or WAV.
2. THE Reporting_API SHALL validate file type from the file content, not from the declared MIME type or file name, and SHALL fully decode photos with a maximum of 40 megapixels.
3. IF validation fails, THEN THE Reporting_API SHALL respond 422 with a rule code and SHALL store nothing.
4. THE Reporting_API SHALL store each object in the private Evidence_Store under a random name and SHALL record its SHA-256 digest, size and content type.
5. THE Reporting_API SHALL compute a perceptual hash for photos and SHALL flag, not reject, exact and near-duplicate photos already stored.
6. IF storage of any object or the database transaction fails, THEN THE Reporting_API SHALL delete the objects already uploaded for that submission and SHALL respond 503.

### Requirement 5: Status history (REQ-C05)

**User Story:** As a citizen, I want to see how my report progresses, so that I know it is being handled.

#### Acceptance Criteria

1. THE Reporting_API SHALL start every Complaint in status `submitted`.
2. THE Reporting_API SHALL append a Status_History entry with time, actor type and note for every status change.
3. THE Reporting_API SHALL return the Status_History with Complaint details.

### Requirement 6: Citizen reporting screens (REQ-C06)

**User Story:** As a citizen on a phone, I want a guided, accessible reporting flow, so that reporting takes seconds and stays safe.

#### Acceptance Criteria

1. THE Web_App SHALL provide Describe (Screen 06), Capture evidence (07), Confirm location (08), Review and submit (09), Confirmation (10), Tracking (11) and My reports (12), and SHALL enable reporting from Citizen home (05) and from the citizen login page for guests.
2. THE Web_App SHALL capture photos only from the live camera, SHALL record voice with the microphone, and SHALL show clear permission-denied and unavailable states with a Safety_Exception path.
3. THE Web_App SHALL never encourage approaching a hazard and SHALL show the safety notice in the flow.
4. THE Web_App SHALL show upload progress, retry and error states, and SHALL keep the Tracking_Credential in memory only and show it once with a copy action.
5. THE Web_App SHALL show AI results only as advisory and preliminary, and SHALL show honest empty states.
6. THE Web_App SHALL send multipart requests without a JSON content type header.

## Out of Scope

- Correlation, incidents, RAG, knowledge graph, risk analysis and repair orchestration (Phase 3).
- Guest-to-account claiming, reopening, feedback and notifications.
- Map tile picking for manual location; manual location uses coordinates and a landmark in this phase.
- PostGIS geography columns and spatial indexes, which Phase 3 adds for correlation.