# WPdx → common OSM/mWater mapping

The shared-schema conversion is `wpdx/scripts/wpdx_mapping.py`, called by the existing
`wpdx/scripts/convert_wpdx.py`. `water_core` owns the types, allowed values, WHO code
format and source resolver. The screenshot's required attributes use markers
(`undetermined`, `conflicting`, `not_applicable`), not NULL. A marker fills the
schema without establishing additional knowledge.

- [Schema-shaped field documentation](WPdx_schema.md): every field, meaning,
  requirement, exact vocabulary and measured WPdx fill/support rate.
- [Before/after audit](WPdx_mapping_audit.md): counts for all 29 fields. Complete
  rules/reasons/confidence and unresolved combinations are in `wpdx/reports/`.
- Notebook: `wpdx/exploratory/notebooks/explore_wpdx_basic.ipynb`.

## Reproduce

```bash
.venv/bin/python wpdx/scripts/convert_wpdx.py \
  --input data/raw/wpdx/wpdx_basic_global.csv \
  --output data/wpdx_basic.parquet \
  --regions /work/courses/dslab/team-02/aulia/eawag-water/data/world.parquet \
  --report wpdx/docs/WPdx_validation.md
.venv/bin/python wpdx/scripts/audit_wpdx.py
.venv/bin/python -m unittest discover -s tests -v
```

The converter refuses an existing output: use a new output path for another run,
and pass it as `--after` to the audit. `data/processed/wpdx_basic.parquet` remains
the original before-baseline; it is not overwritten. Legacy v1 exports are now
rejected because they violate the production contract. Without `--output`, the original
WPdx+ sample inspection still works. No OSM/mWater pipeline was changed.

DuckDB processes the CSV and export. Only distinct source/technology/status
combinations are classified in Python. Region assignment reuses
`water_core.regions.assign`, one country at a time, with the supplied shared
world-region file, with a global polygon order and no stated-country restriction.
Every exported record also passes production `Table.conform` in bounded batches.
No full WPdx table is loaded into pandas.

## Identity, raw data and dates

`source='wpdx'`; `feature_id='wpdx:'+row_id`, preserving the original text,
including commas. `row_id` is complete and unique in this snapshot; stability
across exports and physical-facility identity remain unverified. `activity_id`
is contributor-provided and is missing/repeated; it is not a global key.
For WPdx+ a complete unique `wpdx_id` is preferred; repeated location identifiers
need a separate observation key. `raw` contains only non-null original survey
`#` fields, excluding processing outputs `#converted`, `#pay_clean` and
`#subjective_quality_clean`. Unhashed WPdx+ exports use the corresponding original
survey fields. This makes the number of stated fields useful for duplicate priority.
`wpdx_record` preserves the complete CSV row, including derived values, identifiers
and nulls. Applied rules and their evidence are JSON in `evidence`.
`matched` is OSM-only and is absent. `wpdx/scripts/wpdx_schema.py` declares the WPdx
extension: 28 shared production columns plus `wpdx_record`, in group order.

`observed` is the parsed ISO report date. Installation year is not substituted.
Old dates are retained: `1900-01-01` is flagged as a suspected placeholder, and
other pre-2000 dates require provenance review. Syntax alone cannot establish
historical authenticity. No unverified year correction is applied. The notebook
zooms its timeline to the main date range and separately displays older records.

## Source and technology rules

Rules use exact labels, not arbitrary substring matching. Original and cleaned
statements go through `water_core.drinking_water.attributes` and its refinement /
conflict logic. The full combinations, counts and applied rules are exported by
the audit. `facility_type` is a cross-check, never copied as JMP class.

| WPdx evidence | Common object / JMP treatment | WHO component evidence |
|---|---|---|
| Borehole/tubewell | water_well; borehole / improved | S.2; I.6, as defined by the shared Source vocabulary |
| Protected/unprotected well | water_well; corresponding source / improved or unimproved | S.2; I.5 only for protected well |
| Undefined well | water_well; protection remains undetermined | S.2; a pump does not prove protection |
| Exact original Protected Hand Dug Well | Refines a generic well to protected_well | S.2; I.5 |
| Protected/unprotected spring | spring; corresponding source and class | S.3; I.4 only for protected spring |
| Rainwater | water_point; rainwater / improved | S.1; I.1 only with exact roof-collection evidence |
| Surface water | water_point; surface_water / surface_water | S.4/S.5, refined by exact river/stream versus lake/pond labels |
| Piped water | water_point; piped / improved | D.4/D.5; no invented treatment or public-access proof |
| Explicit public tapstand/public outlet | water_tap; public_tap when unambiguous | D.4/D.5 |
| Source plus tapstand | The object can be water_tap; different source statements use the shared resolver | Known upstream components remain; unresolved collection-source interpretation is marked conflicting |
| Kiosk alone | water_point; JMP source/class undetermined | D.3; supply category unknown |
| Delivered/packaged water | water_point; delivered or packaged / improved | D.2 for delivered; no capacity/population assumption |
| Sand/subsurface dam | water_point by default; no automatic surface-water JMP label | I.3 only; detailed source/collection meaning needs review |
| Exact Waterwork/Waterworks or explicit tank/tower label, without an explicit collection outlet | Existing water_works/storage_tank/water_tower infrastructure type; JMP not_applicable | Type-defined storage components only; waterworks does not imply treatment |

Where original well/spring/natural-source statements contradict cleaned labels,
we do not silently choose one. A generic `water_point` object and conflict markers
preserve the uncertainty. Source types that agree only on improved/unimproved
can retain that shared class, following the common resolver.

Technology supports partial components: generic hand pump → A.11; the repository's
Afridev/India Mark/PB Mark II deep-well piston mappings → A.4;A.11; rope pump →
A.7;A.11; electric/solar/diesel → A.14/A.13/A.15; hydraulic ram → A.1. Generic
motorized pump gives only A. These are component codes, not complete system
classifications. Unknown treatment and household practices remain undetermined.

## Quality and availability

WPdx defines faecal fields as E. coli / thermotolerant-coliform test evidence from
100 ml samples. A reported Present or positive numerical result, or exact
`Not for drinking`, gives historical `potable=no`. Absent/zero results and
acceptable taste/appearance never give potable=yes. Other contaminant and
method evidence may be missing; the result is not a present-day safety assessment.

Shared availability has only functional, non_functional, seasonal and markers.
The detailed cleaned category remains in wpdx_record/evidence: repair-needed and not-in-use
remain distinct details of functional reports; abandoned is recorded separately.
An exact original status contradicting the cleaned state gives conflicting.
`status_id` means water present at assessment, not mechanical condition. Following
the explicit decision in `wpdx/docs/wpdx_issues.md`, when the original status is empty,
Yes/No supplies reported functional/non-functional availability. A cleaned
Non-Functional with no original status is WPdx's default, not evidence; without
usable presence it becomes undetermined. Contradictions with presence are flagged.
Seasonal reports retain seasonal availability rather than contradicting a dry visit. Most
`Others` values concern funds/management and remain undetermined; only direct
operational statements can refine them.

## Location and processing stages

Country is ISO alpha-2 and region is the shared region key. The shared finishing
spatial assignment searches all production regions, regardless of source-country labels;
original admin names are never inserted as region keys. Unmatched assignments
remain NULL. All 17 originally missing-admin cases have Antarctic coordinates
and incompatible original-country/provenance information; none can be reliably
recovered without source correction. Other unmatched points reflect boundary /
coordinate issues and are listed separately. No coordinates are imputed or swapped.

`included` records explicit candidate exclusions: abandonment first, then reported
negative potability evidence. Non-functionality alone does not remove a physical
infrastructure observation. `reason` is the first exclusion, NULL when included.
`kept=included AND duplicate_of IS NULL`. Within-source duplicate rules now flag
older included reports at the exact same coordinate, selecting the latest dated
report. At the latest date, reports collapse only when a nonmissing original
source agrees (cleaned source is the fallback when original source is absent).
Ties prefer more stated survey fields, then the smallest feature ID. If several
different latest sources exist, an older report needs an agreeing latest source;
otherwise it remains separate. Undated/partial-date and excluded records remain
unlinked. No observations are dropped and no nearby-point matches are inferred.
Cross-source finishing must recompute links/kept after an agreed integration policy.

## Remaining team decisions

1. Confirm whether mixed upstream-source/outlet records should prefer the outlet
   for JMP, rather than retain the shared resolver's conflicts. Resolve raw/clean
   well-versus-spring contradictions with contributors rather than bulk guessing.
2. Decide whether kiosk-only evidence supports an improved class; the default is
   D.3 with JMP undetermined. Review explicit supply-structure exceptions and
   physical access restrictions before treating every candidate as public supply.
3. Correct the suspect coordinates and review unmatched region assignments; do
   not fill geographic keys from conflicting admin labels.
4. Verify old report dates and review the numerous cleaned/original status conflicts.
5. Agree observation-versus-facility grain and ID stability. For repeated WPdx
   observations, qualify original IDs by contributor/dataset and compare dates.
   For cross-source matches, examine compatible types, distance sensitivity,
   names, provenance and original IDs. Nearby points alone are not proof of identity.
   The existing same-type 5 m/containment/overlap rules are finishing policies;
   cross-source 30–50 m candidates require review and coordinate-accuracy checks.

The definitions of included/kept and the vocabularies are fixed; the open questions
are which source-specific exclusions and duplicate policy to apply. No household
Basic/Limited/Safely Managed service level or factual service capacity is inferred.

The generic object fallback is still a **team-review issue**: kiosk, rainwater
and surface-water collection have no exact shared object type. Required
`feature_type` cannot take an unknown marker. These records retain the previous
`water_point` value with an explicit `evidence.object_type_review` flag, while
their supported source/WHO fields remain available. Agree a shared type addition
or another representation before treating this semantic issue as resolved.
See [issue-by-issue conversion review](WPdx_conversion_review.md).

## References

- [WPdx cleaning/categorization, pp. 1–5 and 10–12](https://www.waterpointdata.org/wp-content/uploads/2022/02/WPdx-Cleaning-and-Categorization-Processes.pdf): automated cleaning and facility categories are imperfect evidence, not ground truth.
- [WPdx data standard](https://www.waterpointdata.org/wp-content/uploads/2021/04/WPDx_Data_Standard.pdf): field meanings, WGS84, report date, water presence, quality tests.
- [WHO/UNICEF JMP drinking-water definitions](https://washdata.org/topics/drinking-water): source classes are distinct from household service levels.
- [WHO Compendium, 2025](https://www.who.int/publications/i/item/9789240113992): component-based system description. The official landing page was accessible; its PDF download returned 403. Exact allowed codes are taken from the existing repository contract.
- Local authority: `water_core/schema.py`, `drinking_water.py`, `who.py`, `regions.py`, `dataset.py` under `water_core/src/`.
