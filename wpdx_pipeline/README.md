# wpdx_pipeline

Water Point Data Exchange (WPdx-Basic) → the shared drinking-water table (`water_core.schema.DrinkingWater` plus
WPdx's lossless `wpdx_record`), mapping version **`wpdx-shared-v4`**, and the statistics and tables documenting it
([../README.md](../README.md)).

```
$WATER_DATA/raw/wpdx/wpdx_basic_global.csv          WPdx-Basic CSV export (input)
$WATER_DATA/derived/regions/world.parquet           shared admin regions (osm_pipeline)
  ──run────▶ derived/wpdx/features/world/drinking_water.parquet   every record, flagged, validated  ──▶ merge_pipeline
             outputs/wpdx/world/drinking_water/validation.md
  ──audit──▶ outputs/wpdx/world/drinking_water/*.csv, wpdx_tables.tex
             derived/wpdx/cache/                    DuckDB spill (safe to delete)
```

## Input

WPdx-Basic, the global export of all records submitted to WPdx ([access data](https://www.waterpointdata.org/access-data/),
[data portal](https://data.waterpointdata.org/)): CSV export of the *WPdx-Basic* dataset, saved as
`$WATER_DATA/raw/wpdx/wpdx_basic_global.csv` (or pass `--input`). Not WPdx+, a filtered and deduplicated subset; a
WPdx+ export with a complete unique `wpdx_id` also runs (`--id-column wpdx_id`).

The snapshot used for the report: 838,209 records × 52 columns, 147 datasets from 128 sources, latest record update
2024-04-18, copied to the cluster 2026-10-26, SHA-256
`3f28b829bd5ea664eaa7626ace834b836c1f04b85bf171e1b113f77b9b2409f3`. The download date and the export query were not
recorded; the checksum (`audit` → `summary.csv`) identifies the file. WPdx does not version its exports: a new download
is a new snapshot and its `row_id`s are not comparable.

## Run

```bash
python -m wpdx_pipeline check   # input columns, regions, writable folders, free space (seconds)
python -m wpdx_pipeline run     # ~10 min, ~3.5 GB peak (DuckDB capped at 2 GB, spills to derived/wpdx/cache)
python -m wpdx_pipeline audit   # ~1 min: statistics and mapping tables of the output
bash slurm/submit.sh wpdx_pipeline/slurm/pipeline.sbatch   # all three on the cluster
pytest wpdx_pipeline/tests      # synthetic records only, no data needed
```

Paths default to `$WATER_DATA` (`water_core.config.Data`); `--input`, `--output`, `--regions`, `--out` override them.
`run` never overwrites its output: move or delete the previous one first. Needs the team environment
(`environment.yml`, which includes `python-duckdb`) and `pip install --no-deps -e wpdx_pipeline` (done by
`slurm/setup_env.sh`).

## Into the merge

`merge_pipeline` finds every `derived/<source>/features/{<area>,world}/drinking_water.parquet`, so after `run` the next
`python -m merge_pipeline run --area <area>` reads the WPdx output (world file, filtered to the area's countries),
conforms its shared columns (`wpdx_record` is dropped) and links it to OSM and mWater (`config.SOURCES`: osm, wpdx,
mwater). Rebuild the merged table, and then the UI, after every WPdx run: a merged table only reflects the WPdx output
it was built from.

## Method

Every rule is listed, with its precedence, rationale, type and the records it affects, in the audit's `rules.csv` /
`wpdx_tables.tex`; assigned values come from executing the mapping on every recognized label
(`categorical_mappings.csv`, `status_cases.csv`, `observed_combinations.csv`). In short:

- **Identity, location**: `feature_id = wpdx:<row_id>` (complete and unique in the file; a snapshot key, not a
  facility id); coordinates must be finite and in range; `country`/`region` from the shared polygons, never from
  WPdx's admin names. `name` is NULL (no point-name field). Dates as precise as stated; historical and 1900 dates are
  flagged, not dropped.
- **Object and source** (`classify`): cleaned and exact raw source labels are statements, resolved by
  `water_core.drinking_water.attributes` (JMP class only where one source states it; contradictions → `conflicting`).
  Object type: public outlet → `water_tap`, then kiosk, named supply structure (infrastructure), then well / spring
  family, else `water_point`. Technology gives WHO abstraction codes only as stated; treatment and household are always
  `undetermined`. WPdx's `facility_type` is not copied.
- **Availability** (`status_mapping`): explicit statuses; WPdx's default `Non-Functional` (empty status) is no
  statement, then `#status_id` (water present on the visit) decides (team decision); contradictions → `conflicting`.
- **Potability, inclusion**: "Not for drinking" or a positive faecal test → `potable = no` and excluded; otherwise
  `undetermined`. Abandoned → excluded (takes precedence). Non-functional records stay included.
- **Duplicates**: the latest full-date report at exactly the same coordinate represents older ones; same-day reports
  only collapse for the same stated source. Nothing is dropped; `kept = included AND duplicate_of IS NULL`.
- **v4 (2026-11-27)**: WPdx's cleaning maps raw "protected spring" → *Protected Well*, "unprotected spring" →
  *Unprotected Well* and "spring" → *Protected Spring* in 100% of the snapshot's records, and raw "fully functional"
  and three other functional labels → *Non-Functional*. These cleaned labels are functions of the raw label, not
  second statements: they are ignored (`CLEANING_ARTEFACTS`, `CLEANING_DEFAULT_STATUS`). Versus v3: 55,062 records
  are springs instead of conflicting water points, 7,326 springs no longer claim protection, 21,289 records are
  functional instead of conflicting.

## Limitations

- Snapshot provenance: download date unknown; `row_id` is not stable across exports.
- Exact-coordinate duplicates only: 66,833 kept records have a kept record of the same type within 5 m that is not
  linked (the shared `DEDUP` would link them); the team review asked for the exact-coordinate rule. Needs a team
  decision; the merge's 10 m cross-source matching does not resolve it.
- Availability is the state on the report date, not today; 361k records rely on the reported presence of water.
  48,800 report dates (2024–25, mostly one dataset) are later than the snapshot's last update and win "latest".
- Coordinates are only checked numerically: 579 records lie in another country than WPdx states, 17 in Antarctica,
  22 outside every region.
- No shared feature type for kiosks, rainwater, surface water or piped collection points: generic `water_point`.

## Modules

| Module | Role |
|---|---|
| `__main__.py` | CLI: `check`, `run`, `audit`; default paths |
| `convert_wpdx.py` | read the CSV as text, identifiers, coordinates, target schema (`build_pipeline`); export and full validation (`export_and_validate`) |
| `wpdx_mapping.py` | the rules: `classify`, `status_mapping`, regions, potability and inclusion (`harmonize_shared`), duplicates, contract checks (`validate_contract`) |
| `wpdx_schema.py` | `WpdxDrinkingWater` = `DrinkingWater` + `wpdx_record` |
| `audit_wpdx.py` | statistics and tables for the report |

History: [archive/](archive/README.md).
