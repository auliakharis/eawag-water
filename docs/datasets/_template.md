# Dataset: [NAME]

> **Status:** Not started | Exploring | Imported | Mapped | Ready for integration  
> **Owner:** [Name]  
> **Last reviewed:** YYYY-MM-DD  
> **Scope:** Core infrastructure | Population / validation | Supplementary

## 1. Source and access

| Property | Value |
|---|---|
| Provider / maintainer | TODO |
| Dataset URL | TODO |
| Documentation / data dictionary | TODO |
| Download or API method | TODO |
| Access restrictions | TODO |
| License / redistribution rules | TODO |
| Version / extraction date | TODO |
| Raw file location (cluster) | TODO |
| Import script / notebook | TODO |

**Reproducible acquisition steps:**

```bash
# TODO: Commands to download or retrieve a small sample.
```

## 2. Scope, grain and coverage

- **What one record represents:** [e.g. water point, infrastructure asset, system, service area, country-year statistic]
- **Geometry:** Point | Line | Polygon | Mixed | None
- **Coordinate reference system (CRS):** TODO
- **Temporal coverage / observation date field:** TODO
- **Geographic coverage:** TODO
- **Swiss records or Switzerland extract:** TODO (method, count, limitations)
- **Approximate volume:** TODO records; TODO size
- **Relevant water infrastructure categories:** TODO
- **Important caveat:** Infrastructure presence is not equivalent to safely managed water service.

## 3. Raw schema and useful fields

Document *actual source column names*, not guessed equivalents. Add rows as needed.

| Raw field / tag | Data type | Meaning / unit | Null rate | Example (non-sensitive) | Proposed standardized field | Transformation / caveat |
|---|---|---|---|---|---|---|
| TODO | TODO | TODO | TODO | TODO | TODO | TODO |

**Categorical values observed:**

| Raw category / code | Source meaning | Proposed common category | Confidence | Open question |
|---|---|---|---|---|
| TODO | TODO | TODO | High / Medium / Low | TODO |

## 4. Geometry, identifiers and provenance

- **Source ID / uniqueness:** TODO
- **Coordinates or geometry fields:** TODO
- **CRS conversion required?** TODO
- **Invalid / missing geometry:** TODO
- **Point vs. system vs. network ambiguity:** TODO
- **Source organization / original record URL:** TODO
- **Observation and last-updated dates:** TODO
- **Preserve original labels / raw properties in:** TODO

## 5. Data-quality assessment

| Check | Finding | Action / risk |
|---|---|---|
| Missing coordinates | TODO | TODO |
| Invalid geometries / CRS | TODO | TODO |
| Missing IDs | TODO | TODO |
| Within-source duplicates | TODO | TODO |
| Possible overlap with OSM / mWater / WPdx | TODO | Do not remove until matching rules are agreed |
| Inconsistent terminology | TODO | TODO |
| Completeness / geographic bias | TODO | TODO |
| Time / recency limitations | TODO | TODO |
| Source license / permitted reuse | TODO | TODO |

## 6. Proposed harmonization mapping

**Candidate common fields (proposal, not yet agreed schema):**

| Common field | Meaning | Raw source field(s) | Rule | Uncertainty / notes |
|---|---|---|---|---|
| `source` | Dataset identifier | TODO | Fixed source label | TODO |
| `source_id` | ID in originating system | TODO | Preserve as string | TODO |
| `record_kind` | Asset / water_point / system / service_area / statistic | TODO | Classify by source semantics | TODO |
| `asset_type` | Common infrastructure category | TODO | Map via controlled vocabulary | TODO |
| `original_type` | Unaltered source category | TODO | Preserve verbatim | TODO |
| `geometry` | Spatial feature | TODO | Reproject to agreed CRS | TODO |
| `observed_at` | Observation date | TODO | ISO date if known | TODO |
| `operational_status` | Functionality if available | TODO | Preserve unknown separately | TODO |
| `properties` | Unmapped source-specific attributes | TODO | Retain without data loss | TODO |

**Fields that cannot be mapped safely:** TODO

**Questions for the team:**
- Should assets, individual water points, water systems and service areas live in separate linked tables?
- Which common classification should we use (WHO reference, OSM-derived, or a custom hierarchy)?
- Which source and time fields are mandatory?

## 7. Cross-source integration and overlap

- **Likely overlaps with:** TODO
- **Potential candidate matching signals:** distance, type, name, operator, source IDs, observation date (validate suitability)
- **Conflicting attributes / resolution needed:** TODO
- **Deduplication status:** Not attempted (expected for initial Switzerland prototype)
- **Provenance rule:** Never discard original source IDs or silently overwrite conflicting values.
- **Important distinction:** Spatial proximity alone does not prove two records represent the same asset.

## 8. Import and reproducibility

**Environment and dependencies:** TODO

**Small-scale test:**

```bash
# TODO: command that loads a limited sample and prints schema + basic statistics
```

- **Input path:** TODO
- **Output path / format:** TODO (e.g. GeoParquet / GeoPackage)
- **Cluster execution:** Login-node metadata inspection only; use course-approved compute jobs for substantive processing.
- **Run date and result:** TODO
- **Counts before / after filtering:** TODO
- **Errors / blockers:** TODO

## 9. Initial exploration and figures

- **Plot:** [Link to figure in repository]
- **What it shows:** TODO
- **Known sampling / coverage bias:** TODO
- **Useful descriptive statistics:** TODO

## 10. Population and validation relevance

- **Can this source provide service areas or population served directly?** TODO
- **Could it support a WorldPop overlay? What assumptions would be necessary?** TODO
- **Possible comparison to JMP country estimates:** TODO
- **Uncertainty / validation limitations:** TODO

## 11. Decisions, open issues and next actions

### Decisions made
- [ ] TODO — decision, rationale, date, and owner

### Open questions
- [ ] TODO

### Next actions
- [ ] Obtain and inspect a reproducible sample
- [ ] Confirm fields and categorical values with actual data
- [ ] Implement a Switzerland extract (if records exist)
- [ ] Review mappings with teammates
- [ ] Add a plot and link to import script

## 12. References

- [Source homepage](URL)
- [Source documentation](URL)
- [Related classification or methodological reference](URL)
