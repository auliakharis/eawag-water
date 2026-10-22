# osm_pipeline

Rule-based extraction of drinking-water features (access points + supply infrastructure, building on
Nirandjan et al. 2022) from OpenStreetMap into the shared schema ([../README.md](../README.md)). Scales from a
country extract on a laptop to the planet on a 16 GiB SLURM job (the `dslab_cpu` maximum).

```
source .osm.pbf ──prefilter──▶ stage .osm.pbf (one pass: everything below needs)
                ──backend────▶ batches (feature_id, tags, geometry)
                ──rules──────▶ verdict and attributes per candidate (feature_type, included, reason, JMP / WHO)
                ──finish─────▶ country, region, duplicate_of, kept, validated (`water_core.dataset`; builds the
                               shared regions from the admin boundaries)
                ─────────────▶ $WATER_DATA/derived/osm/features/<area>/<category>.parquet
```

| Module | Role |
|---|---|
| `config.py` | `Context`: area, source extract (`OSM_PBF`, `--pbf` or the area's default), backend (`OSM_BACKEND`), paths |
| `check.py` | preflight: source, osmium, writable folders, free space, land polygons |
| `tags.py` | `Sel` (tag selector), tag cleaning: typo/legacy aliases, case, lifecycle prefixes |
| `pbf.py` | osmium-tool: `stage` (prefilter once), `filtered` (derived from a covering stage), `tags_count` |
| `rules.py` | `Category` = output table + ordered `TypeRule`s (tags → shared `FeatureType`) + ordered exclusions + derived attributes; no category knowledge |
| `categories/` | one module per category (`drinking_water.py`), registered in `categories/__init__.py`; `jmp_who.py`: JMP / WHO from tags |
| `backends/` | `extract(source, selectors) -> [batch loaders]`; `pyosmium` (default) or `quackosm` builds geometries |
| `regions.py` | builds the shared admin regions: admin_level 4 regions tiling the countries, land areas |
| `schema.py` | the OSM output tables: `water_core.schema` tables plus the OSM source column `matched` |
| `pipeline.py` | wires backend → rules (parallel over batches) → `water_core.dataset.finish` |
| `discover.py` | proposes alias candidates (typos) for review |
| `cli.py` | `python -m osm_pipeline [--area A] [--pbf P] [--backend B] [-v] COMMAND [category ...]` |

Commands: `check`, `prefilter`, `regions`, `extract`, `discover`, `schema`; jobs: `slurm/pipeline.sbatch` (check,
prefilter, extract), `slurm/discover.sbatch`. `--pbf` runs any area on another extract, e.g. a small country file
for quick tests; regions are rebuilt whenever the extract changes.

## Resource use

Measured on 2 cores; the world column is extrapolated from DACH and Africa.

| Step | DACH (6.2 GB) | Africa (7.9 GB) | World (~85 GB), estimated |
|---|---|---|---|
| prefilter (osmium, one pass set) | 7.6 min | ~10 min (est.) | 2–2.5 h |
| regions (once per source, cached) | 17 s | 45 s | 5–15 min |
| extract: geometries + classify + dedup | 15 s | 53 s | 10–20 min |
| peak memory | 0.9 GB | 2.0 GB | well under 16 GB |

The `--time=04:00:00` (the `dslab_cpu` maximum) leaves margin for slow reads from network scratch; a timed-out job resumes from the last finished step. Design choices behind it:

- **One read of the planet.** `prefilter` writes a stage file with every selector of every category plus the admin
  boundaries; regions and extraction derive their inputs from it. Rule, exclusion or alias changes for
  already-selected tags never touch the planet again; new selectors need a new `prefilter` pass.
- **C++ geometries.** The `pyosmium` backend builds geometries with libosmium (~6x less CPU than QuackOSM) and
  reproduces QuackOSM's rules (validated object by object on DACH and Africa; only malformed multipolygons with
  nested or touching rings differ). `--backend quackosm` (optional install) runs the reference implementation.
- **Bounded memory, per-core efficiency.** Batches of 100k rows are loaded and classified in one worker per granted
  core; raw tag dicts never reach the main process; no blanket geometry validation (one big lake alone takes
  ~30 s to validate).
- **Resource-aware.** osmium and workers use the cores SLURM grants (`sched_getaffinity`), not the node's.
- **Robust and resumable.** Outputs are written atomically and cached, so resubmitting skips finished steps. Objects
  the rules fail on are skipped and listed in `outputs/osm/<area>/<category>/rule_errors.csv` instead of aborting
  the run; missing geometries, missing node locations and invalid boundaries are tolerated; dedup is deterministic.

## OSM columns and rules

`feature_id` is `osm:node/<id>`, `osm:way/<id>` or `osm:relation/<id>`; `observed` is the latest ISO date in
`check_date` / `survey:date`; `raw` holds the tags (without GDAL metadata tags such as `source`, `note`, `fixme`,
`ele`); `matched` is the selector that pulled the object in. Attributes hold only what the tags state; the rules
are in `categories/drinking_water.py` (potability, exclusions) and `categories/jmp_who.py` (JMP / WHO,
availability).

## Extending

- **Exclusion**: a function `(tags, feature_type) -> reason | None` in the category module, appended to
  `exclusions`; add a row to the table in `tests/test_drinking_water.py`.
- **Typo**: review `outputs/osm/<area>/<category>/alias_candidates.csv`, copy accepted rows into `tags.py`.
- **Feature type**: add it to `water_core.drinking_water.FeatureType` (layer, WHO codes), then a `TypeRule` here.
- **Category**: its feature types, enums and table in `water_core`, a module in `categories/` defining `CATEGORY`,
  registered in `categories/__init__.py`; rerun `prefilter` (new selectors).
- **Backend**: a `ParquetBackend` subclass with `convert` in `backends/`, chosen in `get_backend`.
