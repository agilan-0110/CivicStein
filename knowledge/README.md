# CivicStein Engineering Knowledge Base

This directory contains the authoritative engineering manuals, regulatory standards, and technical references collected for CivicStein's Retrieval-Augmented Generation (RAG) pipeline and infrastructure dependency knowledge graph.

All source metadata, SHA-256 checksums, verification statuses, and redistribution assessments are indexed in [sources.json](sources.json).

## Directory Structure

```text
knowledge/
├── README.md
├── sources.json
└── documents/
    ├── water_supply/
    ├── roads/
    ├── drainage/
    ├── electricity/
    ├── streetlights/
    └── cross_infrastructure/
```

## Collected Sources by Domain

### 1. Water Supply (`documents/water_supply/`)
- **CPHEEO Manual on Operation and Maintenance of Water Supply Systems (2005)** (`cpheeo_2005_om_water_supply.pdf`, 3.37 MB, 500 pp.)
  - *Relevance:* Underground pipeline leakage, unaccounted-for water (UFW) / non-revenue water (NRW), transmission/distribution network O&M (Chapters 4, 8), pipeline repair procedures (Chapter 10), and water audit & leakage control (Chapter 15).
- **Portland Water Bureau — About Main Breaks** (`pwb_about_water_main_breaks.md`, 9.4 KB, clean Markdown)
  - *Relevance:* Water main failure causes, 24/7 emergency dispatch, valve isolation, repair, and street/service restoration workflows.
- **Oregon Health Authority — Best Management Practices for Water Main Repairs (2025)** (`oha_bmp_water_main_repairs.pdf`, 720 KB, 3 pp.)
  - *Relevance:* Regulatory main repair scenarios (positive pressure vs. depressurized), trench dewatering below pipe invert, 1% chlorine disinfection, post-repair flushing, and coliform sampling.

### 2. Roads (`documents/roads/`)
- **FHWA Geotechnical Aspects of Pavements (FHWA NHI-05-037, 2006)** (`fhwa_geotech_pavements_nhi_05_037.pdf`, 15.99 MB, 598 pp.)
  - *Relevance:* Moisture effects on subgrade soil, subsurface drainage (Chapter 5), remediation of unsuitable subgrades (Chapter 7), and Chapter 8: Construction and Design Verification for Unbound Pavement Materials (subgrade prep, compaction QC/QA).
- **NRIDA / NRRDA Managing Maintenance of Rural Roads in India (2014)** (`nrida_gmmr_2014_road_maintenance.pdf`, 7.37 MB, 194 pp.)
  - *Relevance:* Pavement deterioration mechanisms, road drainage (Section 4.4), pavement repair (Section 4.5), road condition classification (Section 4.7), and maintenance prioritization & scheduling (Chapter 6).
- **NRIDA SOP for Rural Road Maintenance — PBMC via e-Marg** (`nrida_sop_pbmc_road_maintenance.pdf`, 402 KB, 40 pp.)
  - *Relevance:* Routine defect rectification (potholes, edge drops, shoulder rain cuts, roadside drains), inspection workflows, and coordinated repair sequencing.

### 3. Drainage (`documents/drainage/`)
- **NDMA National Disaster Management Guidelines: Management of Urban Flooding (2010)** (`ndma_urban_flooding_guidelines_2010.pdf`, 15.05 MB, 190 pp.)
  - *Relevance:* Urban stormwater drainage design & O&M (Chapter 4), drainage blockages/encroachments (Section 4.23), integrated urban flood risk management (Chapter 5), and emergency response (Chapter 7).
- **UAOA / WASH Institute — Storm Water Management & Urban Flooding Mitigation Strategies (2023)** (`uaoa_swd_design_approach.pdf`, 1.29 MB, 36 pp.)
  - *Relevance:* Urban waterlogging causes, stormwater drainage design/O&M failures, and wastewater interception into storm drains.

### 4. Electricity (`documents/electricity/`)
- **Central Electricity Authority (Measures relating to Safety and Electric Supply) Regulations, 2023** (`cea_safety_regulations_2023.pdf`, 1.71 MB, 84 pp.)
  - *Relevance:* Statutory Indian electrical safety regulations covering general safety & earthing (Chapters III–IV), <=650V and >650V installations (Chapters V–VI), and overhead lines & underground cables (Chapter VII), including damp/water-exposed installation hazards.

### 5. Streetlights (`documents/streetlights/`)
- **EESL Handbook on Quality Control for Street Lighting Projects (2017)** (`eesl_qc_handbook_street_lighting.pdf`, 706 KB, 36 pp.)
  - *Relevance:* LED street lighting components, IP/IK ingress protection against water/dust, luminaire electrical/mechanical testing, and quality control inspection flowcharts.

### 6. Cross-Infrastructure & Geohazards (`documents/cross_infrastructure/`)
- **USGS Fact Sheet 165-00: Land Subsidence in the United States (2000)** (`usgs_fs165_00_land_subsidence.pdf`, 4.18 MB, 4 pp.)
  - *Relevance:* Subsurface water impacts on ground stability, aquifer compaction, soil drainage, and sinkhole subsidence affecting buried utilities and surface pavements.
- **USGS Circular 1182, Part III: Collapsing Cavities / Sinkholes (1999)** (`usgs_circ1182_part3_sinkholes.pdf`, 1.44 MB, 4 pp.)
  - *Relevance:* Mechanics of subsurface cavity collapse, surface runoff diversion, groundwater fluctuations, and cascading failures across water/drainage/road infrastructure.

## Limitations & Redistribution Notes

1. **Redistribution Restrictions (Keep Local):**
   - Only the **3 U.S. Federal Government sources** (`fhwa_geotech_pavements_nhi_05_037.pdf`, `usgs_fs165_00_land_subsidence.pdf`, `usgs_circ1182_part3_sinkholes.pdf`) are confirmed **Public Domain** (17 U.S.C. § 105) and suitable for public GitHub redistribution.
   - All **9 Indian government / municipal / state sources** either carry explicit non-commercial restrictions (e.g., CPHEEO 2005) or lack explicit open-redistribution licenses. They are marked `"github_redistributable": false` in `sources.json` and **must remain local** (e.g., gitignored or excluded from public repository pushes).
2. **Unavailable / Replaced Sources:**
   - **CPHEEO / MoHUA Manual on Storm Water Drainage Systems (2019):** `cpheeo.gov.in` timed out and `mohua.gov.in` returned a JavaScript/WAF challenge without direct PDF links. Replaced with NDMA's *Management of Urban Flooding* (2010) and UAOA/WASH Institute's *SWD Design Approach* (2023).
   - **NRIDA Quality Assurance Handbook Vol. I:** `pmgsy.nic.in` timed out, and the `uprrda.org` copy was a 301.5 MB scanned image-only PDF. Replaced with text-searchable NRIDA maintenance manuals (`nrida_gmmr_2014_road_maintenance.pdf` and `nrida_sop_pbmc_road_maintenance.pdf`).
