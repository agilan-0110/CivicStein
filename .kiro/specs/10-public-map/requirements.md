# Requirements Document

## Introduction

Spec 10 adds an unauthenticated public infrastructure map and public incident detail built from sanitized backend data, plus a staff-approved public safety notice. "I'm also affected" participation is deferred.

## Glossary

- **Public_Incident**: A sanitized view of a non-merged incident.
- **Public_Status**: `reported`, `repair_planned`, `repair_in_progress`, `awaiting_verification` or `resolved`, derived from the incident, plan and task state.
- **Public_Notice**: A short safety message published by a supervisor or administrator.

## Requirements

### Requirement 1: Public map data (REQ-M01)

**User Story:** As a resident, I want to see nearby infrastructure incidents and their progress, so that I know what is being handled.

#### Acceptance Criteria

1. THE system SHALL expose `GET /api/v1/public/incidents` without authentication, returning open and closed non-merged incidents with coordinates, filterable by domain and Public_Status, paginated and rate limited.
2. EACH Public_Incident SHALL contain only the incident reference, primary domain, domains, Public_Status, approximate location rounded to 3 decimal places (about 110 m), report count, task progress counts by department, opened time, closed time and the Public_Notice.
3. THE system SHALL NOT expose complaint references, descriptions, citizen identities, contact details, guest credentials, evidence, exact coordinates, priority scores, intelligence results, hypotheses, task notes or staff identities.
4. THE system SHALL expose `GET /api/v1/public/incidents/{reference}` with the same fields plus a public-safe milestone timeline, and SHALL return 404 for merged or unknown incidents.

### Requirement 2: Public safety notices (REQ-M02)

**User Story:** As a supervisor, I want to publish a safety notice, so that residents are warned without seeing internal analysis.

#### Acceptance Criteria

1. THE system SHALL let a supervisor of an involved department or an administrator set or clear a Public_Notice of at most 280 characters with a reason, writing an audit entry.
2. THE public interface SHALL show the notice with the fixed advice to keep away and contact emergency or utility services.

### Requirement 3: Map interface (REQ-M03)

**User Story:** As a resident on a phone or desktop, I want a usable map, so that I can browse incidents.

#### Acceptance Criteria

1. THE frontend SHALL render the map with React Leaflet and OpenStreetMap tiles with visible attribution, with category and status filters, a detail panel, and loading, empty and error states, responsive on mobile and desktop.
2. THE frontend SHALL show the demonstration notice that CivicStein is a simulated workflow, not an official service.
