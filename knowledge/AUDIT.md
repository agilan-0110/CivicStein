# Knowledge Audit

Generated 2026-12-03T14:53:44+00:00 by `backend/scripts/audit_knowledge.py` (auditor a1, pypdf==7.2.0). Machine-readable results: [audit_report.json](audit_report.json).

Every value under *measured* was computed from the local file during this run. Values under *recorded* and *claimed* come from `sources.json` and were not corrected. The `relevant_chapters_and_pages` text of every Source is **unverified**. PDF metadata dates describe file production, not publication.

## Summary

- Sources listed: 12 (metadata `total_sources`: 12)
- Status counts: `ok` 12
- Blocking Sources (missing, checksum_mismatch, invalid, no_extractable_text): none
- Unlisted files under `documents/`: 0
- Identical-SHA256 groups: 0; near-duplicate text pairs (Jaccard >= 0.9): 0
- Duplicate Source ids: none
- `github_redistributable: true` (as recorded): `fhwa-nhi-05-037-geotech-pavements`, `usgs-fs-165-00-land-subsidence`, `usgs-circ-1182-part3-sinkholes`

## Sources

| Source | Status | Size match | SHA256 match | Pages (claimed / actual) | Avg chars/page | Pages < 50 chars | Year (recorded / PDF meta) |
|---|---|---|---|---|---|---|---|
| `cpheeo-2005-om-water-supply` | ok | yes | yes | 500 / 500 | 2704.5 | 13 | 2005 / 2022 |
| `pwb-about-water-main-breaks` | ok | yes | yes | - / - | - | - | 2025 / - |
| `oha-bmp-water-main-repairs` | ok | yes | yes | 3 / 3 | 2637.3 | 0 | 2025 / 2025 |
| `fhwa-nhi-05-037-geotech-pavements` | ok | yes | yes | 598 / 598 | 1858.7 | 0 | 2006 / 2006 |
| `nrida-gmmr-2014-road-maintenance` | ok | yes | yes | 194 / 194 | 1659.5 | 8 | 2014 / 2014 |
| `nrida-sop-pbmc-maintenance` | ok | yes | yes | 40 / 40 | 1530.0 | 1 | 2020 / 2019 |
| `ndma-urban-flooding-2010` | ok | yes | yes | 190 / 190 | 2422.8 | 8 | 2010 / 2011 |
| `uaoa-swd-design-approach-2023` | ok | yes | yes | 36 / 36 | 478.7 | 1 | 2023 / 2023 |
| `cea-safety-regulations-2023` | ok | yes | yes | 84 / 84 | 3463.0 | 0 | 2023 / 2023 |
| `eesl-qc-handbook-street-lighting-2017` | ok | yes | yes | 36 / 36 | 2134.8 | 0 | 2017 / 2017 |
| `usgs-fs-165-00-land-subsidence` | ok | yes | yes | 4 / 4 | 4194.5 | 0 | 2000 / 2001 |
| `usgs-circ-1182-part3-sinkholes` | ok | yes | yes | 4 / 4 | 2210.0 | 0 | 1999 / 2000 |

## Findings per Source

### `cpheeo-2005-om-water-supply`

- Title (recorded): Manual on Operation and Maintenance of Water Supply Systems
- File: `knowledge/documents/water_supply/cpheeo_2005_om_water_supply.pdf`
- PDF metadata (informational): Producer: iLovePDF; ModDate: D:20220802161002Z
- Pages under 50 extracted characters: [107, 126, 347, 384, 387, 388, 390, 391, 393, 394, 395, 396, 397]
- Licensing (recorded): All rights reserved (non-commercial reproduction prohibited without prior permission of Ministry of Urban Development, Govt. of India). Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Chapter 4: Transmission of Water (pp. 55-72); Chapter 8: Distribution System (pp. 171-186); Chapter 10: Repair of Pipe Line (pp. 212-226); Chapter 15: Water Audit and Leakage Control (pp. 343-368). Total 500 PDF pages.
- Issues:
  - 13 of 500 page(s) have fewer than 50 extracted characters (image-only, blank or figure pages)
  - recorded publication_year 2005 differs from PDF metadata year 2022 (informational)

### `pwb-about-water-main-breaks`

- Title (recorded): About Main Breaks (Water Main Failure Response and Restoration)
- File: `knowledge/documents/water_supply/pwb_about_water_main_breaks.md`
- Licensing (recorded): Municipal government public information page (City of Portland); redistribution rights uncertain. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Full page (clean Markdown conversion, 9,373 bytes): causes of main breaks, emergency response, valve isolation, repair, and service restoration.
- Issues: none

### `oha-bmp-water-main-repairs`

- Title (recorded): Best Management Practices for Water Main Repairs
- File: `knowledge/documents/water_supply/oha_bmp_water_main_repairs.pdf`
- PDF metadata (informational): Title: Best Management Practices for Water Main Repairs; Author: DWS; Producer: Adobe PDF Library 25.1.51; Creator: Acrobat PDFMaker 25 for Word; CreationDate: D:20250707182547-07'00'; ModDate: D:20250821091734-07'00'
- Licensing (recorded): State government regulatory guidance (Oregon Health Authority); redistribution rights not explicitly open-licensed. Keep local; verify before public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Pages 1-3 (complete 3-page regulatory BMP): Repair Scenarios (positive pressure vs. depressurized), Preparation & Trench Dewatering, Repair Band & Cut-In Disinfection (1% chlorine), Post-Repair Flushing, Residual Monitoring, and Coliform Sampling.
- Issues: none

### `fhwa-nhi-05-037-geotech-pavements`

- Title (recorded): Geotechnical Aspects of Pavements (Reference Manual, Publication No. FHWA NHI-05-037)
- File: `knowledge/documents/roads/fhwa_geotech_pavements_nhi_05_037.pdf`
- PDF metadata (informational): Title: Geotechnical Aspects of Pavements; Author: FHWA; Producer: Acrobat Distiller 5.0.5 (Windows); Creator: PScript5.dll Version 5.2.2; CreationDate: D:20060526183914Z; ModDate: D:20071113122338-05'00'
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True
- Chapters/pages claim (unverified): Chapter 3: Geotechnical Issues in Pavement Design and Performance; Chapter 5: Geotechnical Inputs for Pavement Design (moisture & drainage); Chapter 7: Design Details and Subgrade Conditions Requiring Special Treatment (remediation of unsuitable subgrades); Chapter 8: Construction and Design Verification for Unbound Pavement Materials (subgrade prep, compaction QC/QA). Total 598 PDF pages.
- Issues: none

### `nrida-gmmr-2014-road-maintenance`

- Title (recorded): Managing Maintenance of Rural Roads in India
- File: `knowledge/documents/roads/nrida_gmmr_2014_road_maintenance.pdf`
- PDF metadata (informational): Title: Guide on Managing Maintenance of Rural Roads in India; Author: Gursharan; Producer: GPL Ghostscript 9.0; Creator: PDFCreator Version 1.2.0; CreationDate: D:20141008164940+05'30'; ModDate: D:20141008164940+05'30'
- Pages under 50 extracted characters: [1, 2, 4, 8, 14, 126, 166, 192]
- Licensing (recorded): Government of India technical manual; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Chapter 1: Rationale & Types of Maintenance (pp. 7-20); Chapter 4: Technical Considerations - 4.4 Drainage (pp. 73-84), 4.5 Pavements (pp. 85-91), 4.7 Classifying Road Condition (pp. 92-97); Chapter 6: Planning, Road Condition Surveys & Prioritising Works (pp. 119-158). Total 194 PDF pages.
- Issues:
  - 8 of 194 page(s) have fewer than 50 extracted characters (image-only, blank or figure pages)

### `nrida-sop-pbmc-maintenance`

- Title (recorded): Standard Operating Procedure for Rural Road Maintenance (Performance Based Maintenance Contract through e-Marg in Defect Liability Period)
- File: `knowledge/documents/roads/nrida_sop_pbmc_road_maintenance.pdf`
- PDF metadata (informational): Title: Microsoft Word - SOP PBMC final copy16122019.docx; Producer: PDF Complete 4.1.33.2002; CreationDate: D:20191216084404Z; ModDate: D:20200110170945+05'30'
- Pages under 50 extracted characters: [37]
- Licensing (recorded): Government of India SOP; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Pages 1-40 (complete SOP): routine maintenance, pothole/edge/drainage defect rectification, service level inspection, and e-Marg defect liability workflows.
- Issues:
  - 1 of 40 page(s) have fewer than 50 extracted characters (image-only, blank or figure pages)
  - recorded publication_year 2020 differs from PDF metadata year 2019 (informational)

### `ndma-urban-flooding-2010`

- Title (recorded): National Disaster Management Guidelines: Management of Urban Flooding
- File: `knowledge/documents/drainage/ndma_urban_flooding_guidelines_2010.pdf`
- PDF metadata (informational): Title: FINAL NDMA Management of Urban Flooding Cover; Producer: Corel PDF Engine Version 1.0.0.458; Creator: CorelDRAW Version 12.0; CreationDate: D:20110207215134
- Pages under 50 extracted characters: [1, 2, 6, 12, 24, 187, 189, 190]
- Licensing (recorded): Government of India guidelines; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Chapter 4: Design and Management of Urban Drainage System (4.4 Drainage Systems, 4.12 O&M, 4.21 Integrated Planning, 4.23 Encroachments; doc pp. 40-53); Chapter 5: Urban Flood Disaster Risk Management (doc pp. 54-74); Chapter 7: Response (doc pp. 86-97). Total 190 PDF pages.
- Issues:
  - 8 of 190 page(s) have fewer than 50 extracted characters (image-only, blank or figure pages)
  - recorded publication_year 2010 differs from PDF metadata year 2011 (informational)

### `uaoa-swd-design-approach-2023`

- Title (recorded): Storm Water Management & Urban Flooding and its Mitigation Strategies (SWD Design Approach)
- File: `knowledge/documents/drainage/uaoa_swd_design_approach.pdf`
- PDF metadata (informational): Title: PowerPoint Presentation; Author: Shrinidhi@washinstitute.org; Producer: Microsoft® PowerPoint® 2010; Creator: Microsoft® PowerPoint® 2010; CreationDate: D:20230901103904+05'30'; ModDate: D:20230901103904+05'30'
- Pages under 50 extracted characters: [22]
- Licensing (recorded): Training/technical presentation hosted on state government portal; redistribution rights uncertain. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Pages 1-36 (complete technical deck): waterlogging causes, stormwater drainage design & O&M issues, wastewater interception in storm drains, and mitigation strategies.
- Issues:
  - 1 of 36 page(s) have fewer than 50 extracted characters (image-only, blank or figure pages)

### `cea-safety-regulations-2023`

- Title (recorded): Central Electricity Authority (Measures relating to Safety and Electric Supply) Regulations, 2023
- File: `knowledge/documents/electricity/cea_safety_regulations_2023.pdf`
- PDF metadata (informational): Producer: iLovePDF; ModDate: D:20230616052243Z
- Licensing (recorded): Statutory Gazette of India regulation; redistribution terms of third-party/PDF compilation not explicitly open-licensed. Keep local; verify before public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Chapter III: General safety requirements (pp. 7-12); Chapter IV: General conditions relating to supply and use of electricity (pp. 12-15); Chapter V: Safety provisions <=650V (pp. 15-17); Chapter VI: Safety provisions >650V (pp. 17-24); Chapter VII: Safety requirements for overhead lines and underground cables (pp. 24-33). Total 84 PDF pages.
- Issues: none

### `eesl-qc-handbook-street-lighting-2017`

- Title (recorded): Handbook on Quality Control for Street Lighting Projects of EESL
- File: `knowledge/documents/streetlights/eesl_qc_handbook_street_lighting.pdf`
- PDF metadata (informational): Title: Handbook on Quality Control for Street Lighting Projects of EESL; Author: Dhrubak Banerjee; Producer: Microsoft® Word 2013; Creator: Microsoft® Word 2013; CreationDate: D:20170912140355+05'30'; ModDate: D:20170912140355+05'30'
- Licensing (recorded): Corporate/PSU technical handbook (EESL / PwC); explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False
- Chapters/pages claim (unverified): Chapter 2: Establish Performance Goals & LED Street Lighting Components (pp. 8-13); Chapters 3-6: Quality Control, Testing, IP/IK Protection & Field Inspection; Section 7.1: Quality Control Flowchart (p. 34). Total 36 PDF pages.
- Issues: none

### `usgs-fs-165-00-land-subsidence`

- Title (recorded): Land Subsidence in the United States (USGS Fact Sheet 165-00)
- File: `knowledge/documents/cross_infrastructure/usgs_fs165_00_land_subsidence.pdf`
- PDF metadata (informational): Title: LandSubsidence.indd; Producer: Adobe PDF Library 4.16; Creator: Adobe InDesign 1.5.2; CreationDate: D:20010406133302-04'00'; ModDate: D:20021008112428-04'00'
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True
- Chapters/pages claim (unverified): Pages 1-4 (complete fact sheet): subsurface water impacts, aquifer-system compaction, organic soil drainage, and karst/evaporite sinkhole subsidence.
- Issues:
  - recorded publication_year 2000 differs from PDF metadata year 2001 (informational)

### `usgs-circ-1182-part3-sinkholes`

- Title (recorded): Land Subsidence in the United States (USGS Circular 1182) — Part III: Collapsing Cavities (Sinkholes)
- File: `knowledge/documents/cross_infrastructure/usgs_circ1182_part3_sinkholes.pdf`
- PDF metadata (informational): Title: Part3.Introduction; Author: Genevieve Comfort; Producer: Acrobat Distiller 4.0 for Macintosh; Creator: PageMaker 6.5; CreationDate: D:20000630101440; ModDate: D:20000630101452Z
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True
- Chapters/pages claim (unverified): Pages 1-4 (Circular pp. 107-110): mechanics of subsurface cavity collapse, surface runoff diversion, groundwater fluctuations, and human-induced sinkhole triggers.
- Issues:
  - recorded publication_year 1999 differs from PDF metadata year 2000 (informational)

## Cross-checks

- Unlisted files: none
- Identical SHA256: none
- Near-duplicate text: none

## Failed downloads (as recorded in sources.json)

- **CPHEEO / MoHUA Manual on Storm Water Drainage Systems (2019)**: cpheeo.gov.in timed out; mohua.gov.in returned a JS/WAF challenge page without direct PDF links. Replaced with NDMA Management of Urban Flooding Guidelines (2010) and UAOA/WASH Institute SWD Design Approach (2023).
  - attempted: https://cpheeo.gov.in/cms/manual-on-storm-water-drainage-systems---2019.php
  - attempted: https://mohua.gov.in/publication/manual-on-storm-water-drainage-systems--2019.php
- **NRIDA / PMGSY Quality Assurance Handbook for Rural Roads Vol. I**: pmgsy.nic.in timed out; uprrda.org copy was 301.5 MB scanned image-only PDF. Replaced with NRIDA/NRRDA Managing Maintenance of Rural Roads in India (2014) and NRIDA SOP for Performance Based Maintenance Contract (PBMC).
  - attempted: http://pmgsy.nic.in/downloads/QAHVolI.pdf
  - attempted: https://uprrda.org/wp-content/uploads/2025/03/QAHBVIdec16-compressed.pdf
