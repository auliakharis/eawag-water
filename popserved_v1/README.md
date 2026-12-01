# popserved: population served and harmonised WASH definitions

The population-served component of the unified global water database. It provides:

- **Definitions:** harmonised vocabularies for drinking-water source types, sanitation facilities, JMP
  service ladders, WHO system templates, technologies and management typologies, plus a field dictionary
  for system records ([docs/definitions.md](docs/definitions.md), [docs/vocabularies.md](docs/vocabularies.md)).
- **Top-down estimates:** people using each service level for 232 countries, 2000–2024, by urban, rural
  and total, and for regions and the world. These are JMP 2025 shares × UN population, with JMP-style
  aggregation.
- **Re-estimation:** a re-implementation of the JMP interpolation and extrapolation rules, so new survey
  data points (from `classify.py`) give JMP-comparable estimates.
- **Finer granularity:** people by service level for admin units, a 1 km grid and any polygon. JMP
  national urban/rural shares are spread over WorldPop 100 m population with sub-national survey patterns,
  and national totals are kept exact.
- **System-level estimates:** population served by utilities, schemes and water points from reported
  figures, connections, volumes, catchments or technology defaults, with ranges, confidence classes and
  reconciliation against national totals.
- **An interactive explorer** (`reports/explorer.html`) with a Kenya map, circle queries, country charts
  and the validation results.

## Global database package

The deliverable for the unified water database is `deliverables/population_served/`. Its schema and method are
in `Population_Served_Schema.docx` inside that folder.

```bash
.venv/bin/popserved build                                            # countries + regions, 2000-2024
.venv/bin/python scripts/global_subnational.py --resolution 1km \
    --points osm_world_drinking_water.parquet                        # ADM1/ADM2 for 191 countries, ~4 min
.venv/bin/python scripts/build_database.py                           # -> deliverables/population_served/
.venv/bin/python scripts/build_reference_tables.py                   # -> deliverables/reference_tables/
nohup scripts/run_overnight.sh > data/processed/global/run_100m.log 2>&1 &   # 100 m + per-feature estimates
```

Per-feature population (`osm_feature_population.parquet`, 100 m run) comes from `src/popserved/feature_estimates.py`:
people within 1 km of every feature, and for access points `min(capacity, dependent people in the catchment shared
between active points)`, where the dependent share is the local (ADM2, urban/rural) share of people using that class
of source off premises.

### Merged OSM + mWater + WPdx

`deliverables/population_served_merged/` holds a naive merge of the three feature files and the per-feature estimates
re-run on it. See its [README](deliverables/population_served_merged/README.md) and
[assumptions](deliverables/population_served_merged/ASSUMPTIONS.md).

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[spatial,pdf,dev]"
.venv/bin/popserved download --countries KEN,ETH,NGA   # JMP world/regions + country files, UN reference data
.venv/bin/popserved build                              # data/processed/population_served_*.parquet
.venv/bin/popserved validate                           # reproduce JMP figures -> reports/
.venv/bin/python scripts/kenya_case_study.py           # Kenya ADM1/ADM2/1 km + water points
.venv/bin/python scripts/validate_downscaling_ken.py   # out-of-sample test vs KDHS 2022 counties
.venv/bin/popserved query KEN --lon 36.822 --lat -1.286 --radius-km 10
.venv/bin/python scripts/build_explorer.py             # reports/explorer.html
.venv/bin/python -m pytest -q
```

```python
from popserved import query
m = query.load_model("KEN", 2024)
query.served_within(m, lon=38.01, lat=-1.37, radius_km=10)   # Kitui: ~62% surface water
```

## Outputs

| File | Content |
|---|---|
| `data/processed/population_served_country.parquet` | iso3, year, area, service, indicator, pct, area_population, population (~312k rows) |
| `data/processed/population_served_regions.parquet` | Same for SDG / WHO / UNICEF / income groupings and the World |
| `data/processed/KEN/water_ladder_adm1_2024.csv`, `..._adm2_2024.csv` | Kenya people by water-ladder rung per county and sub-county |
| `data/processed/KEN/water_ladder_1km_2024.tif` | ~1 km raster, one band per rung (persons) |
| `data/processed/KEN/water_points_2024.parquet` | WPdx+ points with population-served estimates, ranges and flags |
| `data/processed/KEN/model_water_2024/` | Fitted downscaling model used by `popserved query` |
| `src/popserved/reference/jmp_label_crosswalk_*.csv` | 1,356 water / 1,104 sanitation survey labels → harmonised ids |
| `reports/` | Validation tables and the interactive explorer |

## Validation at a glance

Full detail is in [docs/methodology.md](docs/methodology.md).

- **JMP rules re-implemented.** For 20 countries, 100% of published country-years are reproduced, with a
  mean absolute error of 0.001 pp for safely managed and at least basic water.
- **World aggregates.** Safely managed water in 2024 is 73.71% against JMP's 73.67%: 2.11 billion people
  without it (JMP: 2.1 bn). Surface water is 106 million (JMP: 106 M).
- **Kenya county downscaling, out of sample against KDHS 2022.** The mean error for at least basic water
  falls from 14.5 pp (urban/rural only) to 12.0 pp with an older province pattern; the ceiling with county
  data is 4.9 pp.
- **Water points.** WPdx+ functional points in Kenya account for only ~5% of the JMP total of rural
  non-piped improved users, so inventories need top-down control totals.

## Layout

```
src/popserved/
  reference/      YAML vocabularies (single source of truth) + generated crosswalks and WHO catalogue
  vocab.py        load/validate vocabularies, match free-text labels to harmonised ids
  classify.py     household survey responses (JMP core questions) -> ladder rungs and data points
  jmp_rules.py    JMP interpolation/extrapolation/extension and ladder construction
  served.py       shares -> people; ladder consistency checks
  aggregate.py    regional/global aggregation with M49 imputation and coverage thresholds
  downscale.py    zone x urban/rural x rung model (IPF), outputs by admin unit and grid
  spatial.py      WorldPop strip processing: block sums, zone counts, point catchments
  query.py        population served inside any circle or polygon (100 m)
  systems.py      system-level population served + reconciliation
  crosswalk.py    survey-label crosswalks pooled from JMP country files
  ingest/         JMP, UN (M49, household size), DHS API, geoBoundaries readers
  sources.py      URLs, licences and download helper
scripts/          case study, validation, explorer build, WHO compendium extraction, docs rendering
docs/             definitions, vocabularies (generated), methodology, data sources
tests/            unit tests (no network) + integration tests that run when data/ is present
```

## Next steps

1. Add within-county covariates to the downscaling: water-point density, distance to networks, terrain
   and aridity. Validate on DHS countries with county data.
2. Run the downscaling for more countries. For each, the needs are a DHS/MICS sub-national pattern and the
   name match to geoBoundaries.
3. Ingest utility datasets (regulators, IBNET-style) into the system-record schema and calibrate the
   capacity and consumption defaults per country.
4. Reproduce the JMP safely-managed sanitation (sewer/on-site) and hygiene aggregation.
5. Agree the field dictionary with the rest of the unified-database team (`docs/definitions.md`).
