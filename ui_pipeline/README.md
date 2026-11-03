# ui_pipeline

Pre-tiles and pre-aggregates the merged drinking-water records for the static map in [`../ui/`](../ui/README.md)
([../README.md](../README.md)): vector and raster tiles, stats per region, hexagon and H3 cell, and an estimate of
the population with access.

```
derived/merged/features/<area or world>/drinking_water.parquet   kept records (merge_pipeline)
derived/regions/<area or world>.parquet                          admin regions (area's countries)
population/hrsl/hrsl_general-latest.vrt (+ v1/, v1.5/ COGs)      HRSL population, 1 arcsec (~30 m), Meta / CIESIN
population/worldbank_population.csv                              country names (optional)
  ──HRSL pass──▶ population cells (30 m pixels summed per H3 res-9 cell and region)
  ──model──────▶ nearest access point, then nearest infrastructure for the rest → served
  ──rollups────▶ derived/ui/<area>/   water.pmtiles hex.pmtiles population.pmtiles regions.pmtiles regions.json chunks/
                 derived/ui/cache/<area>/  population cells, density grids, tippecanoe inputs (safe to delete)
```

```bash
python -m ui_pipeline check --area africa   # inputs, tippecanoe, writable folders, free space
python -m ui_pipeline run --area africa     # UI_WORKERS=4 processes by default
bash slurm/submit.sh ui_pipeline/slurm/pipeline.sbatch   # on the cluster ($WATER_AREA)
```

Needs tippecanoe (≥ 2.17, for PMTiles output), rasterio, h3 (v4), Pillow.

## Access model (assumptions)

- **Population cells**: the populated HRSL pixels (1 arcsec, ~30 m) inside the area's admin regions (rasterised at
  pixel centres), summed per (H3 res-9 cell, ~0.1 km², region), at the cell centroid. The browser recomputes on
  the same cells (below), so its results equal the pipeline's.
- **Access points**: kept records with `layer == access_point`, by class (radius, capacity in people; Sphere
  capacities), first match:

  | Class | Rule | Radius | Capacity |
  |---|---|---|---|
  | tap | `feature_type == water_tap` | 500 m | 250 |
  | hand pump / borehole | `who_abstraction` states A.11 (human powered), or `jmp_source == borehole` | 500 m | 500 |
  | open well | `jmp_source` is `protected_well` or `unprotected_well` (dug wells) | 500 m | 400 |
  | other | everything else, incl. unclear wells and springs, and `spring_box` (**default assumption**) | 500 m | 250 |

- **Infrastructure** (`layer == infrastructure`): **placeholder assumptions, not Sphere**: water tower 2,000 m /
  2,000 people, storage tank 1,000 m / 500, covered reservoir 2,000 m / 5,000, water works 5,000 m / 50,000; open
  `reservoir` (mostly dams and ponds) off (2,000 m / 5,000 if enabled in the map). `config.ASSUMPTIONS`.
- **Stage 1**: each cell draws on its **nearest** eligible access point p with great-circle distance ≤ radius(p)
  (mean-radius sphere; ties: lower type code), even if that point is full and another one in reach has room. A point
  serves min(capacity, population drawing on it), shared among its cells in proportion to their population.
- **Stage 2**: each cell's unserved rest (population − served by access points) draws the same way on its nearest
  enabled infrastructure facility. Nobody is counted twice: total served = served by access points + by
  infrastructure.
- **Scenarios**: `all` (every kept point) and `excl_nf` (without `availability == non_functional`, access points and
  infrastructure).
- **Distance bands**: per cell, the distance to its nearest eligible access point and to its nearest enabled
  infrastructure facility (the same points as the stages, whatever their radius and capacity), in bands
  `config.BANDS` (100, 250, 500, 1,000, 2,000, 5,000, 10,000 m).
- Potability is not used; the counts are of kept records whatever the scenario.

## Outputs (`derived/ui/<area>/`)

| File | Content |
|---|---|
| `water.pmtiles` | layer `points`, z8-12 (overzoom beyond, ~2 m precision): kept records (all layers) at lon/lat with `feature_id`, `source`, `feature_type`, `availability`, `jmp_class`, `potable`, `name` (≤ 80 chars), `observed` (≤ day), `capacity` (access points), `members` (`;`-joined ids of the cross-source duplicates it represents, ≤ 10). Every record kept at every zoom, except the densest dropped where a low-zoom tile exceeds 500 kB |
| `hex.pmtiles` | layer `hex`: H3 cells, res 4 at z0-5, res 5 at z6-7, res 6 at z8; `res` and the stats fields but the distance bands (zeros omitted) |
| `population.pmtiles` | 256 px PNG tiles z3-11 (30″ grid up to z8, 3″ grid from z9; overzoom beyond): HRSL density, log colour ramp 1-20,000 people/km², transparent below 1. Written by `pmtiles.py` (GDAL here has no PMTiles raster driver) |
| `regions.pmtiles` | layers `countries` (`iso`, `name`) and `adm1` (`iso`, `name`, `country`), z0-10 |
| `regions.json` | `meta` (fields, sources, scenarios, distance `bands`, model `types`, default `assumptions`, `recent_since`, bounds, `totals`, `regions`: adm1 ids by region row, `chunks`: `[id, bytes, w, s, e, n]`), `countries` and `adm1`: `{iso: {name, bbox, country?, <fields>}}` |
| `chunks/<id>.bin.gz` | per H3 res-3 parent `id`, its population cells and kept records, for the browser recompute (bbox in `meta.chunks`: of the content). gzip of: uint32 `n`, `m`; `m` float64 lon, `m` float64 lat (records); `n` uint32 cell keys (digits 4-9 of the res-9 id, ascending) as deltas; `n` float32 pop; `n` uint16 region row; `m` uint8 each of type code (`meta.types`), availability, source, JMP class (indices in `meta`, 255: other) and recent |

**Stats fields** (every rollup): `n` (access points), `n_src_<source>`, `n_av_<availability>` (functional,
seasonal, non_functional, undetermined, conflicting), `n_jmp_<class>` (improved, unimproved, surface_water,
undetermined, conflicting), `n_recent` (observed on or after `recent_since` = run date minus 5 years; a partial
date such as `2021` counts only if its year is later); per infrastructure type `n_inf_<type>` and `n_inf_nf_<type>`
(non-functional), so the map counts only the enabled types; `pop`, per scenario `pop_within_ap_*`, `pop_served_ap_*` (stage 1), `pop_within_inf_*`,
`pop_served_inf_*` (stage 2: of the rest); `pop_d<m>_<ap|inf>_*`: population whose nearest access point /
facility lies within m metres and beyond the previous band (beyond 10 km: `pop` minus their sum; not in
`hex.pmtiles`).

One table with a row per (H3 res-6 cell, admin region) holds them; hexagons, adm1, countries and `totals` are sums
of its rows, so they add up to the same totals. Points count where they lie (cell) and in their stated `region`;
population in the region of its pixel.

The model is written twice, identically: `access.py` and [`../ui/src/model.ts`](../ui/src/model.ts) (browser).
`node --experimental-strip-types ui/scripts/verify.ts <derived/ui/area> RW,KE,SZ 36.82,-1.29,20` (from `ui/`)
runs the TS model with the default assumptions on the chunk files and compares it with `regions.json`.

| Module | Role |
|---|---|
| `config.py` | settings (assumptions, H3 resolutions, zooms, workers), inputs and outputs |
| `check.py` | preflight |
| `access.py` | model types, nearest point within its radius, `served` (the allocation), the two stages |
| `population.py` | HRSL pass in 1° windows (parallel): population per (res-9 cell, region); density grids |
| `aggregate.py` | the stats table and its rollups |
| `tiles.py` | tippecanoe: points, hexagons, regions |
| `raster.py`, `pmtiles.py` | population PNG tiles, PMTiles v3 writer |
| `pipeline.py` | read, run, write (incl. the chunk files) |

Africa (812,987 kept records, 1.24 B people in HRSL, 15.8 M population cells), 4 workers on 6 cores: ~16 min
(HRSL pass 6 min, model 40 s, tiles 9 min), peak memory 6.7 GB for the process tree; outputs ~570 MB
(population.pmtiles 417 MB; chunks 43.5 MB in 2,484 files, the largest 0.6 MB) plus ~0.9 GB of cache. HRSL has no data for Sudan, Morocco and Somalia: their population (and access) is ~0.
