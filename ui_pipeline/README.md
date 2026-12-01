# ui_pipeline

Pre-tiles and pre-aggregates the merged drinking-water records for the static map in [`../ui/`](../ui/README.md)
([../README.md](../README.md)), with population and reference data, as map **layers**: vector and raster tiles,
stats per region, hexagon and H3 cell.

All input and output locations are set in one file, [`paths.yaml`](paths.yaml) (relative to `root`, by default
`$WATER_DATA`, else `<repo>/data`; `{area}` is the `--area`; a list: the first file that exists). To use another
layout, edit it or pass a copy: `python -m ui_pipeline --paths my_paths.yaml ...` (or `UI_PATHS=my_paths.yaml`).
The defaults:

```
derived/merged/features/<area or world>/drinking_water.parquet   kept records (merge_pipeline)
derived/regions/<area or world>.parquet                          admin regions (area's countries)
population/hrsl/hrsl_general-latest.vrt (+ v1/, v1.5/ COGs)      HRSL population, 1 arcsec (~30 m), Meta / CIESIN
population/ghsl/smod/GHS_SMOD_E2025_GLOBE_R2023A_54009_1000_V2_0.tif  GHS-SMOD 2025, 1 km (Degree of Urbanisation, shown as data)
population/ghsl/pop/GHS_POP_E2025_GLOBE_R2023A_4326_30ss_V1_0.tif     GHS-POP 2025, 30 arcsec (population check)
jmp/JMP_WASH_HH_2025_by_country.xlsx                             WHO/UNICEF JMP 2025 country file (sheet wat)
population/worldbank_population.csv                              country names (optional)
vlm_results.csv                                                  photo checks of mWater records (optional)
  ──HRSL pass──▶ population cells (30 m pixels summed per H3 res-9 cell and region)
  ──models─────▶ nearest point (v1), hybrid (v2: JMP's national on-premises share + points)
  ──rollups────▶ derived/ui/<area>/   water.pmtiles hex.pmtiles population.pmtiles smod.pmtiles regions.pmtiles regions.json chunks/ vlm/
                 derived/ui/cache/<area>/  population cells, GHS-POP per hexagon, density grids, tippecanoe inputs
```

```bash
python -m ui_pipeline check --area africa   # paths.yaml, inputs, tippecanoe, writable folders, free space
python -m ui_pipeline run --area africa     # UI_WORKERS=4 processes by default
python -m ui_pipeline vlm --area africa     # only vlm/ from inputs.vlm (seconds; also part of run)
bash slurm/submit.sh ui_pipeline/slurm/pipeline.sbatch   # on the cluster ($WATER_AREA)
```

Needs tippecanoe (≥ 2.17, for PMTiles output), rasterio, h3 (v4), Pillow, openpyxl, pycountry. GHS data (JRC, open,
attribution): `https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/` → `GHS_SMOD_GLOBE_R2023A/GHS_SMOD_E2025_GLOBE_R2023A_54009_1000/V2-0/`
(30 MB zip) and `GHS_POP_GLOBE_R2023A/GHS_POP_E2025_GLOBE_R2023A_4326_30ss/V1-0/` (484 MB zip), unzipped in place.
JMP: <https://washdata.org/data/downloads> (country files, CC BY 4.0).

## Layers (`catalog.py`)

Two kinds, so the map never presents our computations as data:

- **data**: one existing dataset as published, at its native resolution (raster tiles) or summed into coarser units
  (counts, people) where its resolution allows. Nothing else is mixed in and nothing is distributed in space.
- **model**: our estimates, combining datasets (`inputs`) and adding assumptions.

Every metric is a ratio of additive fields (`value = scale × Σnum / Σden`), so a unit gives the population-weighted
value of its parts (never an average of rates), and declares the `levels` it is defined at (`native`, `hex`, `adm1`,
`countries`): the map offers only those. The catalogue is written to `regions.json` (`meta.layers`); the map builds
its layer list, colours, ladders and comparison table from it, so a new layer is a module computing additive fields
plus a catalogue entry.

| Layer | Kind | Inputs / source | Levels | Metrics |
|---|---|---|---|---|
| `hybrid` Hybrid access (v2) | model | JMP, points, HRSL | all (default admin 1); hybrid − JMP: countries | at least basic (est., with its downscaling range); no water on premises: served by a mapped point / no improved point in reach; downscaling range (pp); hybrid − JMP (pp); scenarios estimated / upper / lower |
| `uncertainty` Uncertainty of hybrid access (Monte Carlo) | model | JMP, points, HRSL | all (default admin 1) | at least basic: median with 90 % interval, 5th / 95th percentile; interval width (pp); mapped share of the estimated access points |
| `legacy` Nearest point (v1) | model | points, HRSL | all | served in total; by access points; within reach |
| `per_person` Water points per person | model | points, HRSL | all | access points per 1,000 people |
| `pop_compare` HRSL vs GHS-POP | model | HRSL, GHS-POP | all | HRSL as % of GHS-POP |
| `points` Mapped water points | data | OSM, mWater, WPdx (merged) | all | access points, infrastructure per 100 km² |
| `jmp` JMP 2025 | data | WHO/UNICEF, national (urban / rural by national definitions) | countries | at least basic; on premises; piped; surface water |
| `hrsl` Population (HRSL) | data | Meta / CIESIN, 30 m | native raster, all | people per km² |
| `ghs_pop` Population (GHS-POP 2025) | data | JRC, 1 km | all | people per km² |
| `smod` Degree of urbanisation (GHS-SMOD 2025) | data | JRC, 1 km | native raster | settlement class (level 2) |

The access comparison (`compare`) puts the models' headline next to JMP's (JMP: whole countries only). JMP's urban / rural values appear on its own row only: they follow
national definitions, and the models are not split by them.

### Common ground

- **Population cells**: the populated HRSL pixels (1 arcsec, ~30 m) inside the area's admin regions (rasterised at
  pixel centres), summed per (H3 res-9 cell, ~0.1 km², region), at the cell centroid. HRSL has no data for Sudan,
  Morocco and Somalia: their population (and access) is ~0 (see `pop_compare`: GHS-POP covers them).
- **JMP** (`jmp.py`): latest year per country (2024 for all but 3 African countries). As data, per country with
  JMP's own population (`jmp_pop`, `jmp_<indicator>`, and `_u` / `_r` for its urban / rural; several countries add up
  weighted by JMP's populations). As a model input, the national share per cell (`pop_jmp_basal`,
  and the on-premises share downscaled along density (below). No estimate: Western Sahara.
- **No urban mask.** JMP's urban / rural follows national definitions, which no grid reproduces. A mask of the
  densest cells (GHS-SMOD class, then density) holding JMP's urban share per country was tried: it barely moved the
  hybrid's country totals (median 0.1 pp) but moved res-6 hexagon values by 10.8 pp on average, a pattern set by one
  arbitrary threshold per country. GHS-SMOD is shown as data instead, and the downscaling below replaces the mask.

### Hybrid access (v2, `hybrid.py`)

At least basic = **on premises** (JMP) + **off premises** (mapped points). Point data cannot show water on premises
(piped into dwelling or yard, own wells), which is most of urban access; the old model's ~16% vs JMP's ~71% was
mostly that (outputs/urban_rural). So per cell i:

- on premises (`downscale.py`): JMP's national improved-on-premises share (`wat_imp_prem_t`) spread along
  population density: `prem_i = expit(a_c + b log10 d_i)`, d the 1 km HRSL density around the cell. a_c is solved
  per country so the cells give back JMP's national share exactly (country totals stay definition-free); one
  steepness b for all countries is fitted to JMP's urban and rural shares (urban approximated by the densest cells
  holding JMP's urban share, used for this one pooled number only). Its **range** [b_lo, b_hi], the steepnesses
  fitting within 1.25× the best error, carries through the model: every hybrid figure has a range (`pop_prem_lo` /
  `_hi`, `pop_h_off_<s>_lo` / `_hi`), wide where a unit mixes dense and sparse places. To be refitted against DHS
  clusters (on-premises water at known locations) when available;
- the others, `D_i = (1 − prem_i) pop_i`, draw on the mapped **access points** within a walk of a 30-minute round
  trip incl. queuing (JMP basic): `reach = (30 − queue) / 2 min × speed / detour` = 641 m (4 km/h, 5 min queue, 1.3
  path detour); infrastructure is not a supply point here (piped networks are in `prem`);
- each point offers `S_j` = Sphere capacity (tap 250, hand pump / borehole 500, open well 400, other 250) ×
  P(functional) × P(improved): 1 / 0 where the record states it (seasonal counts as functional: basic needs no
  year-round supply), else the share among the records stating one in its (class, country), shrunk to the class-wide
  share with 50 pseudo-records (empirical Bayes). 515k of 523k mWater points state no status;
- **allocation** (floating catchments, 3SFCA-type: Wan et al. 2012, with a capacity limit): a cell splits its unmet
  demand over the points in reach in proportion to `w(d) × spare capacity` (Gaussian E2SFCA decay, 0 at `reach`); a
  point asked for more than it has rations every request by the same ratio; unmet demand is offered again to points
  with spare capacity (3 rounds). Nobody is served twice and no point beyond capacity; demand is split, not counted
  at every point in reach (plain E2SFCA's demand inflation);
- **scenarios** bracket the point component: *estimated* (above), *upper* (unknown status / class counted as
  functional and improved; 5 km/h, no queue, 1.2 detour: 1,042 m), *lower* (only points stated functional and
  improved; 641 m).

Fields per cell (people): `pop_h_off_<s>` served off premises, `pop_h_full_<s>` improved point in reach but full,
`pop_h_none_<s>` no improved point in reach; `pop_prem + off + full + none = pop_jmp`.

Africa (2026-11 merge): at least basic 50.3% vs JMP 71.5%; the off-premises part is limited by coverage: ~70% of the
people without water on premises have no mapped improved point within 641 m; capacity binds in cities. A longer
walk barely helps (1.5 km: +2 pp), so the remaining gap is mostly points that are not mapped, the next step
(completeness from source overlap, `modeling_approach.md` §3).

### Uncertainty (Monte Carlo, `uncertainty.py`)

The hybrid rerun `UNC_DRAWS` times (default 30, `UI_UNC_DRAWS`; seeded), every uncertain input drawn at once:

| Input | Draw |
|---|---|
| downscaling steepness | uniform on the hybrid's range [b_lo, b_hi]; country levels solved again (JMP's national share kept) |
| walk | triangular: speed 3.5-4-5 km/h, queuing 0-5-10 min, detour 1.2-1.3-1.4 → reach 417-1,042 m |
| capacity | one factor ×0.8-1.25 (log-uniform) on the Sphere capacities |
| status not stated | group rate (class / feature type × country) from its beta posterior (hybrid's prior, 50 pseudo-records), then each point functional and improved or not |
| unmapped access points | per country, Chapman capture-recapture of the two sources sharing the most points (`seen`: a record and its cross-source duplicates), N(N̂, sd), at most 3× the mapped; fewer than 7 shared points: the missing ratio of a drawn capture-recapture country. Placed on cells in proportion to the people without water on premises, like a mapped point of the country |

Fields per stats row: `pop_mc_dNN` (at least basic in draw NN, people; additive, so `regions.json` gives any selection
its exact quantiles), `n_mc_missing` (estimated unmapped access points, mean of the draws). Every rollup adds its own
`pop_mc_q05`, `_q50`, `_q95` (not additive; `hex.pmtiles` carries these, not the draws). `meta.uncertainty`: settings,
parameters per draw, capture-recapture per country. Limits: the sources share surveys (WPdx ingests mWater), so the
overlap is inflated and the unmapped count is a **lower bound**; places no source surveyed are not counted; JMP's and
HRSL's own errors are not drawn (see `pop_compare`).

### Nearest point (v1, `access.py`)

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

Kept as the reference it was; its known limits (nearest point even when full, points taken as complete, no water on
premises, invented infrastructure capacities, unknown status counted as functional) are what v2 addresses. The model
is written twice, identically: `access.py` and [`../ui/src/model.ts`](../ui/src/model.ts) (browser recompute with
the user's assumptions). `node --experimental-strip-types ui/scripts/verify.ts <derived/ui/area> RW,KE,SZ
36.82,-1.29,20` (from `ui/`) runs the TS model with the default assumptions on the chunk files and compares it with
`regions.json`. The other layers are precomputed only (scenarios instead of live assumptions).

## Outputs (`derived/ui/<area>/`)

| File | Content |
|---|---|
| `water.pmtiles` | layer `points`, z8-12 (overzoom beyond, ~2 m precision): kept records (all layers) at lon/lat with `feature_id`, `source`, `feature_type`, `availability`, `jmp_class`, `potable`, `name` (≤ 80 chars), `observed` (≤ day), `capacity` (access points), `members` (`;`-joined ids of the cross-source duplicates it represents, ≤ 10). Every record kept at every zoom, except the densest dropped where a low-zoom tile exceeds 500 kB |
| `hex.pmtiles` | layer `hex`: H3 cells, res 4 at z0-5, res 5 at z6-7, res 6 at z8; `res`, `area_km2` and the fields the catalogue's metrics read (zeros omitted) |
| `population.pmtiles` | 256 px PNG tiles z3-11 (30″ grid up to z8, 3″ grid from z9; overzoom beyond): HRSL density, log colour ramp 1-20,000 people/km², transparent below 1. Written by `pmtiles.py` (GDAL here has no PMTiles raster driver) |
| `regions.pmtiles` | layers `countries` (`iso`, `name`) and `adm1` (`iso`, `name`, `country`), z0-10 |
| `smod.pmtiles` | 256 px PNG tiles z3-8 (overzoom beyond): GHS-SMOD level-2 classes (GHSL legend colours; water and no data transparent), reprojected nearest to a 30″ WGS84 grid |
| `regions.json` | `meta` (fields, `layers` (catalogue), `hybrid` (reach, capacities, rounds), `jmp_source` (year, population and urban share per country; countries without split / estimate), sources, scenarios, distance `bands`, model `types`, default `assumptions`, `recent_since`, bounds, `totals`, `regions`: adm1 ids by region row, `chunks`: `[id, bytes, w, s, e, n]`), `countries` and `adm1`: `{iso: {name, bbox, area_km2, country?, <fields>}}` (the `jmp_*` fields: countries only) |
| `chunks/<id>.bin.gz` | per H3 res-3 parent `id`, its population cells and kept records, for the browser recompute of v1 (bbox in `meta.chunks`: of the content). gzip of: uint32 `n`, `m`; `m` float64 lon, `m` float64 lat (records); `n` uint32 cell keys (digits 4-9 of the res-9 id, ascending) as deltas; `n` float32 pop; `n` uint16 region row; `m` uint8 each of type code (`meta.types`), availability, source, JMP class (indices in `meta`, 255: other) and recent |
| `vlm/` | photo checks of mWater records by a vision-language model (`vlm_results.csv`, optional): `meta.json` (shard count, model, counts) and `<n>.json` = `{kept feature_id: [check, ...]}` for the kept records with `fnv1a32(id) % 1024 == n`. A check is attached to the record itself if kept, else to the record it was merged into, so a WPdx / OSM point shows a merged mWater photo. Photos are not copied: only their mWater URL |

**Stats fields** (every rollup):

- counts: `n` (access points), `n_src_<source>`, `n_av_<availability>`, `n_jmp_<class>`, `n_recent` (observed on or
  after `recent_since` = run date minus 5 years), per infrastructure type `n_inf_<type>` and `n_inf_nf_<type>`
  (non-functional), per scenario `n_ok_<s>` and `n_inf_ok_<s>` (towers, tanks, covered reservoirs, works);
- population: `pop` (HRSL), `pop_ghs` (GHS-POP, per res-6 cell and region by pixel centre);
- v1 per scenario: `pop_within_ap_*`, `pop_served_ap_*`, `pop_within_inf_*`, `pop_served_inf_*`, `pop_d<m>_<ap|inf>_*`
  (nearest point within m metres and beyond the previous band; not in `hex.pmtiles`);
- hybrid: `pop_jmp` (population of the countries with a JMP estimate), `pop_jmp_basal` (national share), `pop_prem`
  and `pop_prem_<lo|hi>` (downscaled on premises); per scenario `pop_h_<off|full|none>_<s>` and `pop_h_off_<s>_<lo|hi>`;
- uncertainty: `pop_mc_dNN` per draw, `pop_mc_<q05|q50|q95>` (the unit's own), `n_mc_missing`;
- countries only: `jmp_pop`, `jmp_<basal|lim|unimp|ns|imp_prem|pip>` and their `_u` / `_r` (JMP's population).

One table with a row per (H3 res-6 cell, admin region) holds them; hexagons, adm1, countries and `totals` are sums
of its rows, so they add up to the same totals. Points count where they lie (cell) and in their stated `region`;
population in the region of its pixel.

| Module | Role |
|---|---|
| `config.py` | settings (assumptions, walk, scenarios, H3 resolutions, zooms, workers) |
| `paths.yaml`, `paths.py` | where the inputs and outputs are; loading and checking that file (`--paths`, `$UI_PATHS`) |
| `catalog.py` | the layers: metrics, ladders, scenarios; which fields go to the tiles and get an urban part |
| `check.py` | preflight |
| `population.py` | HRSL pass in 1-degree windows (parallel): population per (res-9 cell, region); density grids; GHS-POP per (res-6 cell, region) |
| `jmp.py` | JMP country file: latest estimates per country, national shares per cell, people per country |
| `access.py` | v1: model types, nearest point within its radius, `served`, the two stages |
| `downscale.py` | v2: JMP's national on-premises share along population density: pooled steepness, its range, country levels |
| `hybrid.py` | v2: reach of a walk, supply (capacity × functional × improved), floating-catchment allocation |
| `uncertainty.py` | Monte Carlo of v2: drawn inputs, completeness by capture-recapture, quantiles per unit |
| `aggregate.py` | the stats table and its rollups |
| `tiles.py` | tippecanoe: points, hexagons, regions |
| `raster.py`, `pmtiles.py` | raster PNG tiles (population density, GHS-SMOD classes), PMTiles v3 writer |
| `vlm.py` | photo checks of mWater records (`vlm_results.csv`) per map point → `vlm/` |
| `pipeline.py` | read, run, write (incl. the chunk files) |

Africa (1.34 M kept records, 1.24 B people in HRSL, 15.8 M population cells), 4 workers on 12 cores: HRSL pass 6 min
(cached), GHS-POP 12 s, models ~1.5 min (v2 for three scenarios ~40 s), tiles ~10 min; peak memory ~12 GB; outputs ~700 MB (population.pmtiles 437 MB; chunks ~44 MB) plus ~1 GB of cache.
