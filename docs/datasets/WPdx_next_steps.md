# WPdx: decisions and next steps

Updated 3 November 2026. The schema definitions are already fixed by `water_core`
and the team's schema table; the remaining decisions concern evidence and processing policy.

## Current result

`data/wpdx_basic.parquet` contains all 838,209 valid-coordinate observations:
28 production shared columns plus WPdx's lossless `wpdx_record`, without OSM-only
`matched`. Within-source exact-coordinate repeats are flagged, never dropped. The original
`data/processed/wpdx_basic.parquet` remains the before-baseline.

The new version uses lowercase source, prefixed record IDs, ISO report dates,
shared country/region keys, supported JMP/WHO mappings, explicit unknown/conflict
markers, and traceable raw/rule evidence. This is still an **observation-level
candidate inventory**, not a verified list of distinct functioning public facilities.

[Field definitions and fill rates](WPdx_schema.md) ·
[Mapping rules](WPdx_mapping.md) · [Before/after audit](WPdx_mapping_audit.md).

## Group decisions still needed

| Decision | Current defensible default | What would resolve it |
|---|---|---|
| Source versus outlet | Keep shared-resolver conflicts when borehole/spring/surface-water and tap statements describe different stages | Agree whether JMP should follow the collection outlet, while WHO retains the upstream component |
| Cleaned versus original category/status | Preserve contradictions; do not silently choose a well over a spring or functional over non-functional | Review the largest combinations with source/contributor evidence and version approved corrections |
| Kiosks, rainwater and surface collection | Source/WHO evidence is mapped, but generic object types remain flagged | Agree exact additions to the shared feature-type taxonomy; also review supply-structure exceptions |
| Location quality | Shared finishing searches all regions; only points outside all boundaries remain NULL | Correct the 17 suspect Antarctic-coordinate records at source; inspect other unmatched coordinates |
| Observation versus facility identity | Keep dated observations; row_id is unique only within this snapshot | Verify ID stability and define how repeated surveys link to a physical facility |
| Duplicate finishing | Exact-coordinate latest-report and tied-date/source rules now apply within WPdx | Review ambiguous same-coordinate sources and agree cross-source evidence requirements and source precedence |
| Candidate inclusion / public access | Exclude explicit abandonment and negative-quality evidence; keep other historical infrastructure observations | Agree additional access/functionality filters for each analysis, rather than treating all candidates as current supply |

`included` means the record passed the selected exclusion rules. `reason` is the
first exclusion. `kept` means `included AND duplicate_of IS NULL`, calculated at
finishing and recomputed after combining sources. Their definitions do not need
to be reinvented. Empty links do not establish physical uniqueness: undated,
ambiguous and nearby-but-not-exact observations may still require review.

## Practical next steps

1. Review the largest unresolved source/technology combinations and cleaned/raw
   status conflicts using the audit CSVs. Start with common patterns rather than
   one-off text guesses.
2. Correct or confirm suspect coordinates and dates with contributors. Valid
   coordinate ranges and a parsable old date do not establish a correct location
   or genuine historical survey. Original values are retained.
3. Review the exact-coordinate observation links and agree cross-source rules. Use
   contributor-qualified original IDs, type, names, dates and provenance as well
   as distance. Examine candidate matches at several radii; nearby facilities
   can be distinct. Shared contributing mWater records can also appear in WPdx.
4. Run a small integration trial with OSM and mWater. Recheck common keys,
   markers, schemas and source-specific provenance; inspect actual overlapping
   examples before scaling up.
5. Version any approved rules, regenerate a new export, and rerun the audit and
   tests. Recompute kept through shared finishing/combination when duplicate
   policy is agreed. Do not overwrite the original audit baseline.

Do not use source class or historical functionality to assign household Basic,
Limited or Safely Managed service. Treatment, household practices, capacity,
reliability and public physical access need additional evidence.
