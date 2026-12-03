# CivicStein — Consolidated Frontend Implementation Correction Backlog

This backlog consolidates all minor visual, copy, navigation, and layout corrections deferred from the Stitch UI/UX design batches (Screens 01–32) to frontend implementation.

---

## Global / Cross-Screen Corrections

1. **Route-Derived Navigation & Breadcrumbs (Screens 15–16, 22–24, 26, 31):**
   - Derive sidebar active states and top breadcrumbs from the active route rather than static labels:
     - Screen 15: `Command Center / Incidents` (`Incidents` active)
     - Screen 16: `Command Center / Incidents / INC-2026-0042` (`Incidents` active)
     - Screen 22: `Command Center / Tasks` (`Tasks` active)
     - Screen 23: `Command Center / Tasks / TSK-042-04` (`Tasks` active)
     - Screen 31: `Administration / Users` (`Users` active)
2. **Synthetic Placeholder Neutralization (Screens 03, 05, 12, 13, 31):**
   - Replace synthetic city/zone/government email placeholders (`name@agency.gov`, `@civicstein.gov`, `@water.gov`, `@drainage.gov`, `CITIZEN PORTAL · CHENNAI ZONE`, `NODE: #82-TAMILNADU`, `Ward 82 Adyar Zone`, `Chennai & Greater Metro`) with neutral demo/example values (`official@example.org`, `citizen@example.com`, etc.).
3. **No Unsupported IoT/Sensor Claims (Screens 14, 19):**
   - Ensure queue descriptions and field recommendations do not reference out-of-scope IoT/SCADA/GPR hardware telemetry; use citizen observations, media evidence, and authorized manual field checks (e.g., Screen 19: `"Authorized manual acoustic & valve isolation check"`).
4. **Security & Authorization Enforcement (Screens 03, 22–26):**
   - Guest tracking tokens must use `>=256-bit` high-entropy tokens per `.kiro/steering/security.md` (not `"12-char Incident Token"`).
   - Enforce task dependencies and role/department permissions on the backend API, not solely via disabled UI controls.

---

## Screen-Specific Corrections

### Batch 1 — Brand and Public Experience
- **Screen 03 (Login — `d75a38179808498398b47b947449ea9a`):**
  - Remove the duplicate `"Report an Issue as Guest"` + `"Track Report with Reference & Tracking Credential"` block at the top of the card; keep it once under `OR CONTINUE WITHOUT ACCOUNT`.
  - Update email input placeholder to `official@example.org or citizen@example.com`.

- **Screen 03 refinement (Phase 1, implemented):** the single shared login page is replaced by three role-specific portals. `/login` is the light-first citizen portal (registration, guest entries). `/official/login` and `/admin/login` are dark Graphite & Lime staff portals with portal badges and no registration or guest options. The backend accepts only the portal's roles, so the Screen 03 "Access Channels & Authorization" explainer and "Official or Citizen Email" placeholder are no longer used.

### Batch 2 — Citizen Experience
- **Screen 05 (Citizen Home — `c06904cf07274a569e12a2b2a00dcbc5`):**
  - Remove `"CITIZEN PORTAL · CHENNAI ZONE"` sub-banner text and prevent category subtitle truncation (`Roads & Pave...`, `Leaks, low press...`, `Flooding, blocka...`).
- **Screen 06 (Describe the Issue — `5783593e9e5f4402ba5e2ec0773aa764`):**
  - Update top app bar title from `"Report Step 1 Incident ..."` + shield icon to `"Report an Issue"` + geometric network node logo.
  - Fix bottom CTA label from `"Continue to Location →"` to `"Continue to Evidence →"`.
- **Screen 07 (Capture Evidence — `24f1324f8ecf4b98be9dc3d220639b7e`):**
  - Update top app bar from `"Report Step 1 Incident ..."` + shield icon to `"Report an Issue"` (Step 2) + geometric network node logo.
- **Screen 11 (Complaint Tracking — `9803d69cc52c4777bb376cc63eb12b83`):**
  - Fix bottom navigation bar spacing so the active `"Reports"` label does not overlap the green active indicator bar.
- **Screen 13 (Citizen Profile — `50de8c9f84564756bc90f80ffd7a877e`):**
  - Replace the `"CS"` monogram in the top-left header with the geometric network node icon.

### Batch 3 — Official Command Center & AI Intelligence
- **Screen 14 (Official Overview Dashboard — `e63c18b117ec4a52bc72906b428cdd6c`):**
  - Restore `V. Sundaram` in the sidebar footer, `Command Center / Overview` in the breadcrumb, distinct task/timeline titles (`TSK-5521`, `TSK-5489`), and non-sensor queue descriptions.
- **Screen 17 (AI Intelligence Graph — `1bc863995841410f95d0023ce9e48137`):**
  - Add horizontal pan/zoom padding so far-right department nodes (`Water Supply`, `Roads & Eng`, `Drainage`, `Electricity`) sit cleanly inside the SVG viewport.
- **Screen 18 (Linked Complaints & Evidence — `29e0df038f204ef38e43305f32fd8746`):**
  - Replace the `DRN-1033` thumbnail with a clean photo asset free of corner text.
- **Screen 19 (Root Cause Hypotheses — `2c772edf7b254e038f81092c1860f935`):**
  - Reword `"hydro-acoustic leak detection and pressure sensor verification"` to `"Authorized manual acoustic & valve isolation check"`.

### Batch 4 — Department and Repair Management
- **Screen 22 (Department Task Queue — `0258692781a04717ac18476942fd74be`):**
  - Add responsive horizontal table overflow so the rightmost `Action` (`View Task`) column is never clipped.
- **Screen 24 (Multi-Department Repair Plan — `f9ce7dddca404588be119cfb9a43d51d`):**
  - Render all 6 dependency nodes (`TSK-042-01` through `TSK-042-06`) in a responsive/scrollable DAG viewport with proper padding and non-overlapping edge labels.
- **Screen 25 (Field Repair Evidence Capture — `5c9aaa12ce3e4a86aa66a5a6382a1aec`):**
  - Replace the inherited `"Report Step 1 Incident ..."` top bar with `"Repair Evidence"` + geometric network logo.
  - Ensure `Field Observation Notes` textarea does not clip the bottom line.
  - If supporting dark mode toggle, apply `#FFFFFF` / `#A4ADB8` foreground tokens on `#171A1F` / `#22272E` surfaces; render upload progress, failure, and permission-denied states conditionally at runtime.
- **Screen 26 (Resolution Verification & Closure — `5f90225b989248a084250d7a40a3de0a`):**
  - Remove overlapping text in `Authorized Closure Actions` so `Resolve Incident` and `Close Incident` disabled buttons render cleanly above the gate notice; remove synthetic `"4,000 PSI"` / `"65 PSI"` / `"CLS-8849"` filler.

### Batch 5 — Public Map and Administration
- **Screen 27 (Public Infrastructure Map Desktop — `37a9b9032f8f4d57ad3eeed94bee8ff5`):**
  - Unify surface contrast in Light mode (avoid dark Graphite top header/map container mixed with light search bar, filter strip, and right panel).
- **Screen 29 (Public Incident Detail — `f49479a95dab4459a7b6cde6ea76bdef`):**
  - Replace inherited `"Submission Confirmed"` top bar title with `"Incident Details"`.
- **Screen 31 (User Management — `e5068e6b8c1e410486c314e10dbcf0b6`):**
  - Add responsive horizontal scrolling to the user table so `Department`, `Status`, `Created Date`, `Last Activity`, and `Actions` columns do not clip or overflow.
- **Screen 32 (Department & Permission Management — `74d05bafe5164553862871f637bcac03`):**
  - Omit the top-right `+ Register Domain` button since the 5 infrastructure domains are fixed in MVP scope.
