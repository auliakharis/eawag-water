# WPdx conversion review against wpdx/docs/wpdx_issues.md

The current artifact is `data/wpdx_basic.parquet`. Earlier files under
`data/processed/` are preserved for comparison and are not the corrected export.
Measured results are in [WPdx_validation.md](WPdx_validation.md).

## Fixes at the source

| Reported issue | Converter behavior and validation |
|---|---|
| Uppercase source / unprefixed identifiers | `wpdx`; `wpdx:<row_id>` for Basic, preserving commas. A complete unique WPdx+ ID is preferred when available. Missing/repeated record IDs stop export. |
| Raw-text observation date | Parse the report date to ISO; preserve stated year/month precision and original text. Invalid/missing dates remain NULL; old dates are flagged, not corrected by guesswork. |
| NULL required attributes | Use the production vocabularies and `undetermined`, `conflicting`, `not_applicable`. No fabricated potability, treatment or household service. |
| Raw availability labels / cleaned default | Explicit labels plus original-status checks; default Non-Functional without original status is ignored. Approved Yes/No presence fallback applies only when original status is empty. Contradictory statements are conflicting. |
| NULL inclusion / kept | Apply explicit abandonment/negative-quality exclusions; `kept = included AND duplicate_of IS NULL`. Abandonment reason is exactly `lifecycle:abandoned`. |
| Country / region names and country-restricted assignment | Use production polygons and `water_core.regions.assign`, globally, with the same polygon-order overlap rule as finishing. Processing is partitioned only to bound memory. No source-country/admin-name mapping or coordinate imputation. |
| Repeated observations | Flag older included full-date observations at exact coordinates; do not drop them. Equal-date representatives require agreeing nonmissing stated source. Keep unresolved alternatives separate. |
| Packaged water / sand dam / pumps | Use `Source.packaged`, `Source.sand_dam` and shared `attributes`; retain reviewed hand/solar/electric/diesel abstraction mappings. |
| OSM-only matched | Absent from WPdx. `evidence` holds rules and the fields behind them; a `WpdxColumns` extension stores `wpdx_record`. |
| Raw has derivations and null members | Only non-null survey fields. Explicit processing outputs are excluded even when their headers begin with #. Complete originals and derivations remain losslessly available in `wpdx_record`. |
| Validation based on observed OSM values | Allowed values and nullability come from production `WpdxDrinkingWater`; reference metadata supplies physical shared types/CRS. Every exported row passes production `Table.conform` in batches. |

The common table has **28** columns. OSM's 29th is `matched`; WPdx's 29th is
`wpdx_record`. This is an intentional source-extension difference required by the
issue report, not a claim that their complete column lists are identical.
`dataset.combine(..., DrinkingWater, ...)` selects only the 28 shared columns.

## Duplicate details

The latest **included, full-date** report is the representative at an exact
longitude/latitude. At the latest date, different sources remain distinct.
Agreeing-source ties prefer more original stated fields, then the smallest
feature ID. Original source is preferred; cleaned source is used when absent.
Unknown source never counts as agreement. If several distinct latest sources
exist, older reports without an agreeing latest source remain unlinked.
Excluded/undated/partial-date records remain separate. Links point directly to a
kept representative, never to another duplicate. Cross-source dedup is deferred.

## Decisions not guessed

- **Object taxonomy:** the existing enum has no exact kiosk, rainwater-collection
  or surface-water-collection type. The previous generic `water_point` remains
  flagged in `evidence.object_type_review`. Supported JMP/WHO attributes are
  retained. Agree new shared types or a separate representation; do not call the
  generic fallback a resolved semantic mapping.
- **Borehole plus tapstand:** the shared resolver includes the tap's defined
  source. It gives `water_tap`, conflicting JMP source, improved class and known
  upstream WHO components. Choosing borehole alone would override that shared
  policy; it needs agreement rather than a WPdx-only exception.
- **Identifier stability:** Basic row_id is unique only in this export. Physical
  facility identity and stability between exports are unverified.
- **Locations/dates:** plausible numeric coordinates and parsable historical dates
  do not prove correctness. The Antarctic records and suspected placeholders are
  retained and flagged; source corrections are required.

The report's status_id fallback and exact-coordinate observation rules are
implemented as explicitly approved dataset policies, not silently inferred
mechanical condition or physical identity.

## Reproduce

```bash
.venv/bin/python wpdx/scripts/convert_wpdx.py \
  --input data/raw/wpdx/wpdx_basic_global.csv \
  --reference data/reference/osm_world_drinking_water.parquet \
  --regions /work/courses/dslab/team-02/aulia/eawag-water/data/world.parquet \
  --output data/wpdx_basic.parquet \
  --report wpdx/docs/WPdx_validation.md
.venv/bin/python wpdx/scripts/audit_wpdx.py
.venv/bin/python -m unittest discover -s tests -v
```

The converter refuses to overwrite existing data. For a repeat run choose a new
output path and pass that path to the audit with `--after`.

## Crash-recovery verification

The saved export was revalidated without rerunning conversion: all 838,209 rows
pass the production contract, shared schema/reference CRS checks, and a lossless
comparison of every complete source record with the preserved baseline (zero
mismatches). All 26 regression tests and 14 notebook code cells pass. The refreshed
audit reflects 186,801 within-source links, 631,721 kept observations and 22
unassigned regions. The team decisions above remain open; schema conformance
does not settle object semantics or physical facility identity.

Recovery logs and machine-readable results: `wpdx/reports/recovery_summary.json`,
`recovery_validation.log`, `recovery_tests.log` and `notebook_execution.log`.
