# Knowledge Source Acquisition

Document binaries under `knowledge/documents/` are not committed (see `.gitignore`): most Sources are not cleared for redistribution. This file lists where each Source was obtained and the checksums to verify a local copy. Measured values come from the audit run of 2026-12-03T14:53:44+00:00.

## Steps

1. Download each `source_url` below to its `local_path` (relative to the repository root), for example:
   - PowerShell: `Invoke-WebRequest -Uri <source_url> -OutFile <local_path>`
   - POSIX: `curl -L -o <local_path> <source_url>`
2. Verify the checksum: `Get-FileHash -Algorithm SHA256 <local_path>` (PowerShell) or `sha256sum <local_path>`.
   The value must equal the measured SHA256 below. A different value means the publisher changed the file or the download returned an error page; do not edit `sources.json` to match.
3. Run `python scripts/audit_knowledge.py` from `backend/` and review `knowledge/AUDIT.md`.

Web pages saved as Markdown (for example the Portland Water Bureau page) were converted by hand from HTML. A fresh download returns HTML whose checksum will not match; the recorded checksum identifies the converted file used here. Publisher sites can change or remove files; URLs were not re-checked by the audit.

## Sources

### `cpheeo-2005-om-water-supply`

- Title: Manual on Operation and Maintenance of Water Supply Systems
- Publisher: Central Public Health and Environmental Engineering Organisation (CPHEEO), Ministry of Urban Development, Government of India & World Health Organization (WHO)
- URL: https://kwa.kerala.gov.in/wp-content/uploads/2022/08/Manual-on-OandM-of-water-supply-systems-GOI-2005.pdf
- Local path: `knowledge/documents/water_supply/cpheeo_2005_om_water_supply.pdf`
- Size (recorded / measured): 3,368,769 / 3,368,769 bytes
- SHA256 (recorded): `4a760e0f857105e0f6df1e1eb4a7426d5fd5587483faeafb7343b5551dabf90e`
- SHA256 (measured): `4a760e0f857105e0f6df1e1eb4a7426d5fd5587483faeafb7343b5551dabf90e`
- Audit status: ok
- Licensing (recorded): All rights reserved (non-commercial reproduction prohibited without prior permission of Ministry of Urban Development, Govt. of India). Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `pwb-about-water-main-breaks`

- Title: About Main Breaks (Water Main Failure Response and Restoration)
- Publisher: Portland Water Bureau, City of Portland
- URL: https://www.portland.gov/water/about-portlands-water-system/about-main-breaks
- Local path: `knowledge/documents/water_supply/pwb_about_water_main_breaks.md`
- Size (recorded / measured): 9,373 / 9,373 bytes
- SHA256 (recorded): `ccb36d4bcce0e375f88a954a10830ce06f179f0ce01bbe703c0399a84a894bc3`
- SHA256 (measured): `ccb36d4bcce0e375f88a954a10830ce06f179f0ce01bbe703c0399a84a894bc3`
- Audit status: ok
- Licensing (recorded): Municipal government public information page (City of Portland); redistribution rights uncertain. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `oha-bmp-water-main-repairs`

- Title: Best Management Practices for Water Main Repairs
- Publisher: Oregon Health Authority (OHA), Public Health Division, Drinking Water Services
- URL: https://www.oregon.gov/oha/ph/healthyenvironments/drinkingwater/operations/documents/bmp_repairwatermains.pdf
- Local path: `knowledge/documents/water_supply/oha_bmp_water_main_repairs.pdf`
- Size (recorded / measured): 719,754 / 719,754 bytes
- SHA256 (recorded): `0a635b1dd5f587a4a5d5c826ed2a7cd28fda2b2519fd3d5dad68bfd794e50bf0`
- SHA256 (measured): `0a635b1dd5f587a4a5d5c826ed2a7cd28fda2b2519fd3d5dad68bfd794e50bf0`
- Audit status: ok
- Licensing (recorded): State government regulatory guidance (Oregon Health Authority); redistribution rights not explicitly open-licensed. Keep local; verify before public GitHub redistribution.
- `github_redistributable` (recorded): False

### `fhwa-nhi-05-037-geotech-pavements`

- Title: Geotechnical Aspects of Pavements (Reference Manual, Publication No. FHWA NHI-05-037)
- Publisher: U.S. Department of Transportation, Federal Highway Administration (FHWA), National Highway Institute
- URL: https://www.fhwa.dot.gov/engineering/geotech/pubs/05037/05037.pdf
- Local path: `knowledge/documents/roads/fhwa_geotech_pavements_nhi_05_037.pdf`
- Size (recorded / measured): 15,993,444 / 15,993,444 bytes
- SHA256 (recorded): `5246c1143af08f08168c5935c035f9c967dbe72b391b0bf6853a01d3775379ec`
- SHA256 (measured): `5246c1143af08f08168c5935c035f9c967dbe72b391b0bf6853a01d3775379ec`
- Audit status: ok
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True

### `nrida-gmmr-2014-road-maintenance`

- Title: Managing Maintenance of Rural Roads in India
- Publisher: National Rural Roads Development Agency (NRRDA / NRIDA), Ministry of Rural Development, Government of India
- URL: https://uprrda.org/wp-content/uploads/2024/05/GMMR_2014.pdf
- Local path: `knowledge/documents/roads/nrida_gmmr_2014_road_maintenance.pdf`
- Size (recorded / measured): 7,372,669 / 7,372,669 bytes
- SHA256 (recorded): `8f412dc212c8b1a580925866b3a3b5807ff7cb1ccceba6dce62255384e7689a9`
- SHA256 (measured): `8f412dc212c8b1a580925866b3a3b5807ff7cb1ccceba6dce62255384e7689a9`
- Audit status: ok
- Licensing (recorded): Government of India technical manual; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `nrida-sop-pbmc-maintenance`

- Title: Standard Operating Procedure for Rural Road Maintenance (Performance Based Maintenance Contract through e-Marg in Defect Liability Period)
- Publisher: National Rural Infrastructure Development Agency (NRIDA), Ministry of Rural Development, Government of India
- URL: https://uprrda.org/wp-content/uploads/2024/05/SOP_PBMC.pdf
- Local path: `knowledge/documents/roads/nrida_sop_pbmc_road_maintenance.pdf`
- Size (recorded / measured): 402,310 / 402,310 bytes
- SHA256 (recorded): `a5044cb30d465a04b77d9067cc2597c086479ea86775af990a20227ac78b691b`
- SHA256 (measured): `a5044cb30d465a04b77d9067cc2597c086479ea86775af990a20227ac78b691b`
- Audit status: ok
- Licensing (recorded): Government of India SOP; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `ndma-urban-flooding-2010`

- Title: National Disaster Management Guidelines: Management of Urban Flooding
- Publisher: National Disaster Management Authority (NDMA), Government of India
- URL: https://nidm.gov.in/pdf/guidelines/new/management_urban_flooding.pdf
- Local path: `knowledge/documents/drainage/ndma_urban_flooding_guidelines_2010.pdf`
- Size (recorded / measured): 15,046,313 / 15,046,313 bytes
- SHA256 (recorded): `13b2129848859b89300dfe5f70e9860326cc3a706fb0e8f3a329d26cd0d5b3cd`
- SHA256 (measured): `13b2129848859b89300dfe5f70e9860326cc3a706fb0e8f3a329d26cd0d5b3cd`
- Audit status: ok
- Licensing (recorded): Government of India guidelines; explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `uaoa-swd-design-approach-2023`

- Title: Storm Water Management & Urban Flooding and its Mitigation Strategies (SWD Design Approach)
- Publisher: Urban Administration / WASH Institute (hosted by Uttarakhand Urban Administration)
- URL: https://uaoa.gov.in/sites/default/files/2025-09/SWD%20Design%20Approach.pdf
- Local path: `knowledge/documents/drainage/uaoa_swd_design_approach.pdf`
- Size (recorded / measured): 1,292,278 / 1,292,278 bytes
- SHA256 (recorded): `a4c94ea33eccbb3e30cb301fb3e2e74b4153161172843e3b2d4e5a752f0b1e52`
- SHA256 (measured): `a4c94ea33eccbb3e30cb301fb3e2e74b4153161172843e3b2d4e5a752f0b1e52`
- Audit status: ok
- Licensing (recorded): Training/technical presentation hosted on state government portal; redistribution rights uncertain. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `cea-safety-regulations-2023`

- Title: Central Electricity Authority (Measures relating to Safety and Electric Supply) Regulations, 2023
- Publisher: Central Electricity Authority (CEA), Ministry of Power, Government of India (Official Gazette Notification)
- URL: https://einspectorate.nagaland.gov.in/wp-content/uploads/2023/12/4.-Central-Electricity-Authority-Measures-relating-to-Safety-and-Electric-Supply-Regulations-2023.pdf
- Local path: `knowledge/documents/electricity/cea_safety_regulations_2023.pdf`
- Size (recorded / measured): 1,712,687 / 1,712,687 bytes
- SHA256 (recorded): `2b1ee07ef090f2a0b2c2673e117fdff1e9821c54d5f7812fd77958e1dcf70add`
- SHA256 (measured): `2b1ee07ef090f2a0b2c2673e117fdff1e9821c54d5f7812fd77958e1dcf70add`
- Audit status: ok
- Licensing (recorded): Statutory Gazette of India regulation; redistribution terms of third-party/PDF compilation not explicitly open-licensed. Keep local; verify before public GitHub redistribution.
- `github_redistributable` (recorded): False

### `eesl-qc-handbook-street-lighting-2017`

- Title: Handbook on Quality Control for Street Lighting Projects of EESL
- Publisher: Energy Efficiency Services Limited (EESL) & PwC
- URL: https://eeslindia.org/wp-content/uploads/2020/10/QualityControlHandbookStreetLighting.pdf
- Local path: `knowledge/documents/streetlights/eesl_qc_handbook_street_lighting.pdf`
- Size (recorded / measured): 706,214 / 706,214 bytes
- SHA256 (recorded): `468fcddfe069223a0f7f130f5a308b83b3a85c70be0eeb2368630c31e72e7165`
- SHA256 (measured): `468fcddfe069223a0f7f130f5a308b83b3a85c70be0eeb2368630c31e72e7165`
- Audit status: ok
- Licensing (recorded): Corporate/PSU technical handbook (EESL / PwC); explicit open redistribution license not stated. Keep local; unsuitable for public GitHub redistribution.
- `github_redistributable` (recorded): False

### `usgs-fs-165-00-land-subsidence`

- Title: Land Subsidence in the United States (USGS Fact Sheet 165-00)
- Publisher: U.S. Geological Survey (USGS), U.S. Department of the Interior
- URL: https://water.usgs.gov/ogw/pubs/fs00165/SubsidenceFS.v7.PDF
- Local path: `knowledge/documents/cross_infrastructure/usgs_fs165_00_land_subsidence.pdf`
- Size (recorded / measured): 4,177,421 / 4,177,421 bytes
- SHA256 (recorded): `9902870583d17bae0d40e2f0862f21e85e95dc541097b508dd5aa7414a531e2e`
- SHA256 (measured): `9902870583d17bae0d40e2f0862f21e85e95dc541097b508dd5aa7414a531e2e`
- Audit status: ok
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True

### `usgs-circ-1182-part3-sinkholes`

- Title: Land Subsidence in the United States (USGS Circular 1182) — Part III: Collapsing Cavities (Sinkholes)
- Publisher: U.S. Geological Survey (USGS), U.S. Department of the Interior
- URL: https://pubs.usgs.gov/circ/circ1182/pdf/13Part3.pdf
- Local path: `knowledge/documents/cross_infrastructure/usgs_circ1182_part3_sinkholes.pdf`
- Size (recorded / measured): 1,442,487 / 1,442,487 bytes
- SHA256 (recorded): `5e5e2a4b19e5dcc41eadd177142a7008b1d2cd70b7a4c77c8b42c13b50c37da0`
- SHA256 (measured): `5e5e2a4b19e5dcc41eadd177142a7008b1d2cd70b7a4c77c8b42c13b50c37da0`
- Audit status: ok
- Licensing (recorded): Public Domain (U.S. Federal Government work under 17 U.S.C. 105). Suitable for public redistribution.
- `github_redistributable` (recorded): True

## Sources that could not be obtained

- CPHEEO / MoHUA Manual on Storm Water Drainage Systems (2019): cpheeo.gov.in timed out; mohua.gov.in returned a JS/WAF challenge page without direct PDF links. Replaced with NDMA Management of Urban Flooding Guidelines (2010) and UAOA/WASH Institute SWD Design Approach (2023).
- NRIDA / PMGSY Quality Assurance Handbook for Rural Roads Vol. I: pmgsy.nic.in timed out; uprrda.org copy was 301.5 MB scanned image-only PDF. Replaced with NRIDA/NRRDA Managing Maintenance of Rural Roads in India (2014) and NRIDA SOP for Performance Based Maintenance Contract (PBMC).
