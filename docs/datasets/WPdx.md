# Dataset: Water Point Data Exchange (WPdx+)

> **Status:** Exploring — 1,000-row CSV sample loaded, no production import or harmonization yet  
> **Owner:** Morris  
> **Last reviewed:** 2026-10-14  
> **Scope:** Core drinking-water point data; exploratory WPdx+ sample (not WPdx-Basic)

## 1. Source and access

| Property | Value |
|---|---|
| Provider / maintainer | Water Point Data Exchange (WPdx) |
| Dataset URL | https://www.waterpointdata.org/access-data/ |
| Data explorer | https://data.waterpointdata.org/ |
| Documentation | WPdx Access Data page and published data standard; exact WPdx+ field dictionary still to review |
| Download method | Manual CSV export through WPdx+ explorer; limited to first 1,000 returned rows in this download |
| Access restrictions | Public export succeeded; bulk export/API procedure still to investigate |
| License / redistribution | **To verify** before redistributing raw data |
| Dataset version / extraction date | WPdx+ export downloaded during October 2026; precise export timestamp not recorded |
| Raw file on student cluster | `data/raw/wpdx/wpdx_plus_kenya_sample.csv` |
| Code | Currently inspected through pandas terminal commands; reusable script not yet committed |

**Acquisition:** Downloaded CSV locally from WPdx+, then copied to ETH student cluster with `scp`. This is a convenience sample, **not** evidence that these are all Kenya records or that the selected rows are representative.

## 2. Scope, grain, and coverage

- **Unit of observation:** A WPdx+ water-point record, potentially including processed or derived information. Whether records always represent unique physical water points requires checking (`location_id`, `cluster_size`, `is_duplicate`, history fields).
- **Rows / columns in downloaded sample:** **1,000 rows × 73 columns**.
- **Format:** CSV.
- **Geometry:** Point coordinates in `lat_deg` / `lon_deg`; a WKT-style point column `new_georeferenced_column_` also exists.
- **Coordinates:** Numeric latitude/longitude in degrees; likely WGS84 (`EPSG:4326`), **CRS still to confirm from documentation**.
- **Country observed in sample values:** `Kenya` / `KEN` / `KE`; confirm that **all** 1,000 records are Kenyan via country-value counts.
- **Switzerland:** No coverage in Switzerland.
- **Temporal information:** `report_date`, `created_timestamp`, `updated`; `days_since_report` and `staleness_score` are additional derived-looking recency fields.
- **Water-point categories observed (examples only):** Borehole/Tubewell, Protected Well, Piped Water; category labels Well, Piped Water, Delivered Water.
- **Important caveat:** Infrastructure presence or functionality does not establish that a household receives safely managed drinking-water service under JMP criteria.

## 3. Raw schema and useful fields

The table includes **real CSV column names** and missingness measured on the 1,000-row sample. Proposed common fields are design suggestions, not an agreed schema.

| Raw field | pandas type | Sample missing | Observed examples / role | Candidate common field | Caveat |
|---|---|---:|---|---|---|
| `row_id` | `int64` | 0.0% | 170389 | `wpdx_row_id` | Test uniqueness; not necessarily originating dataset ID |
| `wpdx_id` | string | 0.0% | `6GFPG3W5+84P` | `source_id` | Preserve unchanged; check semantics/uniqueness |
| `location_id` | `int64` | 0.0% | 134079 | `location_group_id` | Could group multiple records/observations; verify |
| `source` | string | 0.0% | Living Water International; Evidence Action | `source_organization` | Distinguish contributor from dataset name WPdx |
| `dataset_title` | string | 0.0% | Source dataset titles | `source_dataset_title` | Provenance |
| `data_lnk` | string | 0.0% | Link to WPdx catalog | `source_dataset_url` | Preserve links |
| `lat_deg` | `float64` | 0.0% | -0.454166667 | `geometry` | Validate coordinate range and CRS |
| `lon_deg` | `float64` | 0.0% | 34.05783333 | `geometry` | Longitude first when constructing geometry |
| `report_date` | string | 0.0% | `2014-06-26T00:00:00.000` | `observed_at` | Parse as date; not equivalent to ingestion date |
| `created_timestamp` | string | 0.0% | `2020-07-21T20:01:34.000` | `created_at_source` | Different from observation date |
| `updated` | string | 0.0% | `2020-07-21T20:01:34.000` | `updated_at_source` | Different from observation date |
| `water_source` | string | 0.5% | Borehole; Protected Spring | `original_source_type` | Original terminology varies |
| `water_source_clean` | string | 2.8% | Borehole/Tubewell; Protected Well | `source_type_standardized` | WPdx-cleaned, not universal mapping |
| `water_source_category` | string | 2.8% | Well; Piped Water | `asset_type` or `source_category` | Must align with chosen hierarchy |
| `water_tech` | string | 25.8% | Borehole; Other... | `original_technology` | Preserve raw value |
| `water_tech_clean` | string | 27.9% | Public Tapstand; Hand Pump - India Mark | `technology_standardized` | Missing on over one quarter |
| `_water_tech_category` | string | 37.3% | Hand Pump; Motorized Pump | `technology_category` | Verify category meanings |
| `facility_type` | string | 0.0% | Improved; Improved - Other | `facility_class` | Do not equate automatically with safely managed service |
| `status` | string | 26.8% | Rehabilitated (repaired) | `original_status` | Different source terminology |
| `status_id` | string | 0.0% | Yes; Unknown; No | `source_status_flag` | Verify exact interpretation before mapping |
| `status_clean` | string | 0.0% | Non-Functional; Functional, needs repair | `operational_status` | Maintain detailed categories |
| `management_clean` | string | 31.8% | Community Management | `management_type` | Optional attribute |
| `install_year` | `float64` | 30.6% | 2014; 2018 | `installed_year` | Optional, sometimes unknown |
| `clean_country_name` | string | 0.0% | Kenya | `country_name` | Confirm country counts |
| `clean_country_id` | string | 0.0% | KEN | `country_iso3` | Standardization to confirm |
| `clean_adm1`, `clean_adm2`, `clean_adm3` | string | 0.0% each | Homa Bay; Mbita; Mfangano Island | `admin_*` | Levels require consistent geographies |
| `local_population` | `float64` | 20.2% | 2266 | analytical attribute | Derived value/methodology to verify |
| `served_population` | `float64` | 20.2% | 1830 | analytical attribute | **Do not interpret as measured service coverage without checking calculation** |
| `is_latest` | `bool` | 0.0% | True | `is_latest_observation` | Check data revision/history conventions |
| `cluster_size` | `int64` | 0.0% | 1; 2; 3 | `cluster_size` | Cluster meaning needs documentation |
| `is_duplicate` | object | 98.9% | True among non-missing values | `duplicate_flag_raw` | **Mostly null; never fill null as False without checking** |

**Other available fields:** `clean_adm4`, `installer`, `rehab_year`, `rehabilitator`, `pay_clean`, `fecal_coliform_presence`, `fecal_coliform_value`, `subjective_quality_clean`, `activity_id`, `scheme_id`, `notes`, `orig_lnk`, `photo_lnk`, `country_id`, distances to roads/cities/towns, `water_point_history`, `rehab_priority`, `_pop_who_would_gain_access`, `crucialness`, `pressure`, `usage_cap`, `days_since_report`, `staleness_score`, `is_urban`, uncleaned administrative and management fields, `public_data_source`, `converted`, `count`, `new_georeferenced_column_`, `lat_lon_deg`. See the CSV for exact names and values.

### Examples of observed classifications (not exhaustive)

| Field | Examples in sample | Harmonization consideration |
|---|---|---|
| `water_source_clean` | Borehole/Tubewell; Protected Well; Piped Water | Mix of source and delivery categories |
| `water_source_category` | Well; Piped Water; Delivered Water | Candidate source-type hierarchy |
| `water_tech_clean` | Public Tapstand; Hand Pump - India Mark; Motorized Pump - Electric | Technology should be separate from asset/source type |
| `status_clean` | Non-Functional; Functional, not in use; Functional, needs repair | Preserve nuances, not just binary functional/nonfunctional |
| `facility_type` | Improved; Improved - Other | Does not by itself imply safely managed water |

## 4. Geometry, identifiers, and provenance

- **Identifiers present:** `row_id`, `wpdx_id`, `location_id`, `activity_id`, and sometimes `scheme_id` (100% missing in this sample).
- **Geometry:** `lat_deg` and `lon_deg` both 0% missing in this sample; valid geographic ranges and duplicated coordinates **not tested**.
- **WKT representation:** `new_georeferenced_column_` contains values like `POINT (34.05783333 -0.454166667)`.
- **Country/admin attributes:** Clean and raw variants are present; retain both to track normalization.
- **Provenance:** `source`, `dataset_title`, `data_lnk`, `public_data_source`, `orig_lnk` (74.8% missing), `photo_lnk` (27.4% missing).
- **Dates:** Preserve reporting dates separately from system creation/update timestamps.
- **Record identity:** `wpdx_id` might be a location code rather than globally unique observation identifier; verify before imposing a unique constraint.

## 5. Data-quality assessment

| Check | Observed result (this 1,000-row sample only) | Next action |
|---|---|---|
| Missing coordinates | 0.0% `lat_deg` / `lon_deg` | Check ranges, invalid points and repeated coordinates |
| Exact duplicate complete rows | **0** | This does **not** rule out duplicated water points |
| `is_duplicate` flag | 98.9% missing | Investigate missing/True semantics; don't infer clean unique locations |
| Missing cleaned water-source type | 2.8% | Preserve raw type and distinguish unknown categories |
| Missing cleaned water technology | 27.9% | Don't make technology mandatory |
| Missing cleaned management | 31.8% | Optional field |
| Missing `install_year` | 30.6% | Optional field; distinguish missing from 0 |
| Missing `served_population` | 20.2% | Investigate methodology before making claims |
| Missing `local_population` | 20.2% | Investigate methodology and sources |
| Missing water-quality measurements | `fecal_coliform_presence` and `fecal_coliform_value` both 100% missing | Cannot assess microbial safety from this sample |
| Missing rehabilitation fields | `rehab_year` and `rehabilitator` both 100% missing | Likely not useful for this sample |
| Geographic bias | Exported first 1,000 rows; example values Kenyan | Check filtering and ordering; not a random or representative sample |
| Temporal bias | Reporting dates include 2013–2014 examples | Plot distribution of `report_date`; don't assume current status |

## 6. Proposed harmonization mapping

| Common concept | WPdx field(s) | Suggested rule / caveat |
|---|---|---|
| Dataset provenance | `source`, `dataset_title`, `data_lnk` | Preserve origin organization and original dataset |
| Primary record key | `row_id`; `wpdx_id`; `location_id` | Keep all initially; decide on observation vs facility identity later |
| `record_kind` | WPdx dataset semantics | `water_point` provisionally; distinguish from larger systems |
| `geometry` | `lon_deg`, `lat_deg` | Construct Point(lon, lat); confirm CRS and validate |
| `asset_type` | `water_source_category`, `water_source_clean` | Map through a reviewed controlled vocabulary |
| `technology_type` | `_water_tech_category`, `water_tech_clean` | Store separately from physical source/asset type |
| `original_type` | `water_source`, `water_tech` | Preserve original source values |
| `operational_status` | `status_clean` + `status_id` | Confirm semantics and preserve detailed status |
| `observed_at` | `report_date` | Convert to date/time |
| `admin_area` | `clean_country_id`, `clean_adm1`–`clean_adm3` | Standardize where possible |
| `population_served_estimate` | `served_population` | Separate derived estimates from directly observed properties |
| `other_properties` | Remaining original fields | Preserve attributes not yet mapped |

**Do not collapse source type, water technology, functionality, and JMP service level into the same column.** They describe different concepts.

## 7. Cross-source integration and overlap

- **With mWater:** Potential overlap is plausible; some `photo_lnk` example values point to `api.mwater.co`. This is **not evidence of matching records**. Examine contributor/provenance and location before claiming overlap.
- **With OSM:** Compare candidate water point locations, feature tags, types, and available metadata.
- **Potential match signals:** Geographic proximity, normalized category, observation date, organization/source, and identifiers where genuinely shared.
- **Deduplication:** Not implemented. Exact-row duplicate count alone is insufficient.
- **Preserve:** All original IDs, values, and source metadata even after standardization.

## 8. Import and reproducibility

**Environment:** ETH D-INFK Student Cluster, Team 02; personal working copy, Python virtual environment with pandas installed.

**Input (relative to repository root):** `data/raw/wpdx/wpdx_plus_kenya_sample.csv`

**Quick inspection:**

```bash
cd /work/courses/dslab/team-02/morris/eawag-water
source .venv/bin/activate
python - <<'PY'
import pandas as pd
p = 'data/raw/wpdx/wpdx_plus_kenya_sample.csv'
df = pd.read_csv(p, low_memory=False)
print('shape:', df.shape)
print('country counts:', df['clean_country_name'].value_counts(dropna=False).to_dict())
print('source categories:', df['water_source_category'].value_counts(dropna=False).head(15))
print('missingness (%):', (100*df.isna().mean()).sort_values(ascending=False).head(15))
print('exact duplicate rows:', df.duplicated().sum())
PY
```

- **Imported:** Successfully read via pandas.
- **Geospatial conversion:** Not yet performed.
- **Switzerland filtering:** Not yet performed.
- **Batch/cluster compute:** Not required for 1,000-row metadata inspection. Run heavy processing using course-approved compute jobs.
- **Git:** Keep `data/` ignored; commit this Markdown document and reusable processing scripts, not bulk data.

## 9. Initial exploration and figures

- **Current empirical output:** 1,000 × 73 shape, field/type listing, per-column missing percentages, three example values per field, 0 exact duplicate full rows.
- **Plot:** Not generated yet.
- **Suggested first plot:** Bar chart of `water_source_category` (or `status_clean`) for the 1,000-row sample, labeled **WPdx+ exported sample — not representative of Kenya**.
- **Suggested second check:** `clean_country_name` counts to verify scope.

## 10. Population and validation relevance

- `local_population` and `served_population` exist but are missing in 20.2% of rows.
- Their definitions and estimation methodology **must be checked** before using them as ground truth or comparing to WorldPop.
- Point location alone is insufficient to infer precise water-service areas or household JMP service levels.
- JMP country-level estimates may later be used as aggregate context or cross-check, but they cannot verify individual water points.

## 11. Decisions, unresolved issues, and next actions

### Confirmed
- [x] Initial 1,000-row WPdx+ sample downloaded and read on the student cluster.
- [x] Actual schema and missingness inspected.
- [x] Candidate harmonization fields identified.

### Unresolved
- [ ] Verify that all sample rows are in Kenya.
- [ ] Confirm official WPdx+ field definitions and sample/export version.
- [ ] Determine the full-download or filtered API workflow for WPdx-Basic.
- [ ] Check whether WPdx has any Swiss records.
- [ ] Validate IDs, lat/lon ranges and logical duplicates, rather than only entire-row duplicates.
- [ ] Agree with teammates on common schema and category hierarchy.
- [ ] Confirm usage rights and data redistribution restrictions.

### Next actions (short)
- [ ] Run country counts and a source/status/category frequency table.
- [ ] Create one bar plot for Thursday's slide.
- [ ] Add a reusable `scripts/inspect_wpdx.py` file.
- [ ] Compare a few real WPdx values to representative OSM tags.

## 12. References

- [WPdx official website](https://www.waterpointdata.org/)
- [WPdx Access Data](https://www.waterpointdata.org/access-data/)
- [WPdx Data Standard](https://www.waterpointdata.org/wp-content/uploads/2021/04/WPDx_Data_Standard.pdf)
- [WPdx data explorer](https://data.waterpointdata.org/)
