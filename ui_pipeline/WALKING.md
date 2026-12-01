# Walking-adjusted Hybrid (MAP friction surface)

Optional Africa-only model, shown in the map as a separate selectable model **Walking accessibility (MAP 2019)**
next to the unchanged Hybrid (v2). Without `--walking` the pipeline, its outputs and the map are as before.

## Method

1. **Routing** (`walking.py`, `walking_pipeline.route`): least-cost walking time from every eligible kept access
   point over the MAP-FS2019 walking-only friction surface (min/m, 30 arcsec), 8-connected, geodesic edge lengths,
   mean endpoint cost per edge. GHS-SMOD open water (class 10) is a barrier; missing friction/SMOD is *unknown*.
   Covered: ≤ 15 min one way (30 min round trip). Tiled with a halo, so tiles equal the whole-grid result.
2. **Population weighting** (`walking_population.py`): HRSL pixel centres are classified by the coverage raster and
   summed per (H3 cell, admin region), as in the existing population pass.
3. **Adjusted Hybrid** (`hybrid.walking_adjusted`): per original res-9 (cell, region), with `P` Hybrid's on-premises
   count, `O` its capacity-limited mapped-point service and `f` the HRSL-weighted covered fraction:
   `adjusted = P + O·f`, before any aggregation, for every scenario and both downscaling ends. Hence
   `0 ≤ adjusted ≤ Hybrid ≤ population` (checked at every level, `hybrid.validate_walking`).
4. **Comparison with JMP** (`walking_report.py`, countries only): walking-adjusted Hybrid vs JMP *at least basic*
   (`basal_t`), and Hybrid's mapped-point service beyond a 30-minute round trip (`pop_h_off − pop_hw_off`) vs JMP
   *limited service* (`lim_t`), over Hybrid's `pop_jmp`, all scenarios → `walking-jmp.csv`, plots of the estimated
   scenario → `walking-jmp.{png,svg}`. The map's stats panel shows the same for a selected country.

## Input: the MAP friction raster (the only additional dataset)

*Explorer:2020_walking_only_friction_surface* (Malaria Atlas Project, CC BY 4.0; Weiss et al. 2020), 723 MB ZIP:

```bash
mkdir -p "$WATER_DATA/accessibility/map_fs2019" && cd "$WATER_DATA/accessibility/map_fs2019"
curl -L -o 2020_walking_only_friction_surface.zip \
  'https://data.malariaatlas.org/geoserver/ows?ResourceId=Explorer%3A2020_walking_only_friction_surface&request=DirectDownload&service=CSW&version=2.0.1'
unzip 2020_walking_only_friction_surface.zip   # -> 2020_walking_only_friction_surface.geotiff
sha256sum 2020_walking_only_friction_surface.geotiff
# 5bf1462c43556622311b42efce77f2957693217aa44aa1ca1e65013452596d97  (725995281 bytes)
```

Path: `inputs.friction` in `paths.yaml` (default `accessibility/map_fs2019/2020_walking_only_friction_surface.geotiff`
under `root`; an absolute path also works). Keep the file name: preflight identifies the file by name and SHA-256
(`src/ui_pipeline/map_walking_2020.json`, also the source and provenance record) and rejects anything else.
All other inputs are the pipeline's usual ones (merged records, regions, HRSL, GHS-SMOD, JMP).

## Run

```bash
python -m ui_pipeline check --area africa --walking
python -m ui_pipeline run --area africa --walking    # map's files incl. walking-jmp.{csv,png,svg}
bash slurm/submit.sh ui_pipeline/slurm/walking.sbatch   # the same on the cluster (4 workers, 24 GB, ≤ 4 h)
```

Budget ≥ 16 GB memory and ~14 GB of cache disk (preflight checks both). Routing is cached in
`<outputs.cache>/walking/<key>/` (key: input fingerprints and code); a rerun resumes from completed tiles.

Afterwards, without routing or rerunning the models:

```bash
python -m ui_pipeline.walking_report --area africa [--out DIR]   # walking-jmp.* again from regions.json + JMP
```

A rerun of `run --walking` reuses the cached routes (and HRSL accounting) as long as the inputs and the walking code
are unchanged.

## Checks

`pytest ui_pipeline/tests/test_walking.py`; in `ui/`: `npm run verify:walking [layers.json]` (the catalogue: a JSON
list of layers, else `public/data/regions.json`'s `meta.layers`, which needs a `--walking` bundle).
