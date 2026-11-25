# WPdx parquet: issues to fix before merging (2026-11-01)

Checked file: `data/wpdx_basic.parquet` (838,209 rows), produced by `wpdx/scripts/convert_wpdx.py` on `origin/morris-branch`.
Reference: the production schema in `eawag-water/water_core` (`schema.DrinkingWater`, vocabularies in
`drinking_water`). Evidence is in the CSVs next to this file (`conform_problems.csv`, `value_counts.csv`, …).

What already matches the reference: the column names and order, the Arrow types, the WKB point geometry in
EPSG:4326, and lon/lat (identical to the geometry on every row).

## Must fix (production `Table.conform` rejects the file, 17 violations)

1. `source` = `WPdx`. It must match `[a-z][a-z0-9_]*`, so it should be `wpdx`.
2. `feature_id` = bare `row_id` (e.g. `1,034`, with a thousands comma). It must be `wpdx:<id>`. `row_id` is only an export
   row key; `wpdx_id` (WPdx+) is the stable id.
3. `observed` is raw text (`2008 Dec 15 12:00:00 AM`). It must be ISO 8601 (`2008-12-15`).
4. `potable` and all six `who_*` are NULL everywhere. `jmp_source`/`jmp_class` are NULL on ~219k rows. Every attribute
   takes a vocabulary value or `undetermined` / `conflicting` / `not_applicable`, never NULL.
5. `availability` holds raw `status_clean` labels. Allowed values: `functional`, `seasonal`, `non_functional`,
   `undetermined`, `conflicting`.
6. `kept` and `included` are NULL everywhere, but they are non-nullable.
7. `country`/`region` hold names (`Uganda`, `Western`). They must be ISO 3166-1 alpha-2 / ISO 3166-2.
   `water_core.dataset.finish` assigns them from the production regions, so don't map them yourself.

## Rule issues (the "undetermined by default" rule: values only from what a record states)

- **Availability**: WPdx sets `status_clean = Non-Functional` whenever `#status` is empty (425,369 rows).
  Map explicit labels only:

  | WPdx value | `availability` |
  |---|---|
  | Functional* | `functional` |
  | Non-Functional, dry season | `seasonal` |
  | non-functional, explicitly stated | `non_functional` |
  | WPdx's default Non-Functional | `undetermined` |
  | status contradicting `#status_id` | `conflicting` |

  10,172 rows with `#status` = "Fully Functional" are cleaned to Non-Functional.
  Decided: when `#status` is empty, `#status_id` ("water available on the day of visit") counts as a statement:
  Yes → `functional`, No → `non_functional` (361k rows).
- **Within-source dedup (your pipeline's job)**: keep the latest report per exact coordinate as representative and flag
  the older ones (`duplicate_of`, never drop). Reports at the same coordinate on the same date collapse only if their
  stated water source agrees; otherwise they are distinct points.
- **Catch-all `water_point`** (fallback rule, ~205k rows): the records don't state the type definition. Map what they do
  state, or add a feature type:

  | WPdx type | Rows | Instead of `water_point` |
  |---|---|---|
  | Kiosk | 66k | water kiosk, WHO D.3 |
  | Surface water | 34k | surface water |
  | Rainwater | 19k | rainwater |
  | Borehole + tapstand | 19k | `water_tap` with source `borehole` |

- `packaged` → `jmp_class=improved` with `jmp_source` NULL: use `Source.packaged`. `Sand or Sub-surface Dam` (4,473 rows)
  falls into the fallback, but `Source.sand_dam` exists.
- The allowed values are taken from the values found in the OSM parquet (`osm_reference`) instead of the `water_core`
  vocabularies. Use `water_core.drinking_water.attributes()`: it derives JMP/WHO codes from the stated sources.
- Stated pump technology is only used as a guard. Map it to WHO abstraction codes: hand pump A.11, solar A.13,
  electric A.14, diesel A.15.
- Abandoned/Decommissioned (5,016 rows): `included=False`, reason `lifecycle:abandoned`.

## Schema hygiene

- `matched` is OSM-only ("selector that pulled the object in"). Drop it for WPdx, put the rule provenance in
  `evidence`, and add WPdx's own columns as a `WpdxColumns` table (see "Adding a dataset" in `eawag-water/README.md`).
- `raw` should contain only the original non-null `#` fields. Today it holds all 52 CSV fields including nulls and WPdx
  derivations, so the dedup priority (number of stated fields) sees 52 for every record.

## Data facts to be aware of (handled downstream, no fix needed)

- Basic is a history of observations: 259,175 rows share an exact coordinate (up to 874 reports at one point).
  UNHCR_Global_2022 and "UNHCR 2022 BH database update" duplicate 17,759 records (see within-source dedup above). A WPdx+
  export (`wpdx_id`, `is_latest`) would make this easier.
- Locations: 17 in Antarctica, 22 outside all regions, 579 in a different country than stated, 328 at sea, 30k
  rounded to ≤2 decimals.
- Dates: 1900-01-01 … 2025-12-07, with placeholders (15k on 1 January, 20k on 2017-07-01).

## Self-check (also for the mWater parquet)

For any source: `merge.inspect.conform_problems(df, water_core.schema.DrinkingWater)` (run from `src/`) must return an
empty list. `python -m merge.inspect` regenerates the WPdx CSVs here (about 45 s; the file path is hard-coded to WPdx).
