# Walking-adjusted Hybrid (MAP friction surface)

Optional Africa-only model, shown in the map as a separate selectable model **Walking accessibility (MAP 2019)**
next to the unchanged Hybrid (v2). Without `--walking` the pipeline and the map are exactly as before.

## Method

1. **Routing** (`walking.py`, `walking_pipeline.route`): least-cost walking time from every eligible kept access
   point over the MAP-FS2019 walking-only friction surface (min/m, 30 arcsec), 8-connected, geodesic edge lengths,
   mean endpoint cost per edge. GHS-SMOD open water (class 10) is a barrier; missing friction/SMOD is *unknown*.
   Covered: ≤ 15 min one way (30 min round trip). Tiled with a proven halo, so tiles equal the whole-grid result.
2. **Population weighting** (`walking_population.py`): HRSL pixel centres are classified by the coverage raster and
   summed per (H3 cell, admin region), exactly as the existing population pass.
3. **Adjusted Hybrid** (`hybrid.walking_adjusted`): per original res-9 (cell, region), with `P` Hybrid's on-premises
   count, `O` its capacity-limited mapped-point service and `f` the HRSL-weighted covered fraction:
   `adjusted = P + O·f`. Applied before any aggregation, for every scenario and both downscaling ends, so
   `0 ≤ adjusted ≤ Hybrid ≤ population` (checked at every level, `hybrid.validate_walking`).
4. **Comparisons**: the stats panel shows adjusted vs original Hybrid vs on premises, and for whole countries JMP
   *at least basic* and *limited service* (`jmp_lim`, over `jmp_lim_pop`: population of countries with a limited
   estimate). `walking_report.py` writes the country table and plots `walking-jmp.{csv,png,svg}`.

## Inputs

`inputs.friction` in `paths.yaml`: the MAP download `accessibility/map_fs2019/2020_walking_only_friction_surface.geotiff`
(identified by SHA-256 in `map_walking_2020.json`), else an Earth Engine export (`../map_fs2019_export.js`) with its
provenance JSON. Preflight rejects any other file.

## Commands

```bash
python -m ui_pipeline check --area africa --walking
python -m ui_pipeline run --area africa --walking          # or: sbatch ui_pipeline/slurm/walking.sbatch
# only the adjusted Hybrid fields and hex tiles, from an existing walking cache (never reroutes):
python -m ui_pipeline.walking_pipeline --adjust-hybrid --area africa
python -m ui_pipeline.walking_report DATA/derived/ui/africa  # replot from walking-jmp.csv
```

Routing caches live in `<cache>/walking/<key>/` (key: input fingerprints and code), adjusted components in
`<cache>/walking-hybrid-<key>/`; the map reads the adjusted hex archive from `meta.hex_tiles`.

## Checks

`pytest ui_pipeline/tests/test_walking.py`; in `ui/`: `npm run verify:walking` (uses `public/data/regions.json`).
