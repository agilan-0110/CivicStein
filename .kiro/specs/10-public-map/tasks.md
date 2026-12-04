# Implementation Plan: Public Infrastructure Map

## Tasks

- [x] 1. Public API
  - [x] 1.1 `/api/v1/public/incidents` and `/{reference}` with coarse location, derived status, progress counts, milestones, rate limit
    - _Requirements: 1.1, 1.2, 1.3, 1.4_
  - [x] 1.2 Staff public notice endpoint with audit
    - _Requirements: 2.1, 2.2_
  - [x] 1.3 Privacy test: serialized public responses contain no complaint references, identities, exact coordinates, priority, hypotheses or staff data
    - _Requirements: 1.3_
- [x] 2. Screens 27, 28 and 29
  - [x] 2.1 React Leaflet map with OpenStreetMap attribution, filters, list and detail panel (stacked on mobile), public incident detail
    - _Requirements: 3.1, 3.2_
- [ ] 3. Deferred
  - [ ] 3.1 Authenticated "I'm also affected" participation (P1, not started)

## Notes

- The map was not checked in a real browser in this session; jsdom tests cover the detail page only.
