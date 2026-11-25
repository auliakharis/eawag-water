# MAP-FS2019 walking accessibility

**Current integration:** Walking accessibility is a separate selectable left-hand model containing walking-adjusted Hybrid v2, not a whole-population walking percentage. The spatial overlay is no longer an active UI control; its corrected raster artifacts and audit are preserved.

For each original `(H3 res-9 cell, admin region)`, let `P` be Hybrid's unchanged on-premises count, `O` its exact original capacity-limited mapped-point service, and `f` the fraction of that cell's HRSL population inside the existing MAP coverage raster. The adjusted count is `P + O*f`. This is equivalent to distributing Hybrid's off-premises service proportionally among HRSL pixels within its cell and retaining only covered pixels. That within-cell proportionality is explicit; no individual household service assignments exist in Hybrid. Missing walking classification contributes zero to `f` while preserving `P`.

The restriction is applied before any res-6, res-5, res-4, administrative or country aggregation, for all three scenarios and both downscaling range endpoints. Because `0 <= f <= 1` and the original components are disjoint, `0 <= adjusted <= original <= population`. Missing JMP denominators remain no estimate. All original components are retained. Coverage displays are bounded at 100% because independently rounded component counts can otherwise exceed their rounded denominator by one person.

To update an existing Africa bundle without pathfinding or rebuilding unrelated layers:

```bash
export PATH=/work/courses/dslab/team-02/morris/miniforge3/envs/eawag-water/bin:$PATH
export PYTHONPATH="$PWD/water_core/src:$PWD/ui_pipeline/src"
export UI_WORKERS=4 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 GDAL_CACHEMAX=128 TIPPECANOE_MAX_THREADS=4
python -m ui_pipeline.walking_pipeline --adjust-hybrid --area africa --data "$PWD/data"
```

This caches HRSL coverage at res-9, recovers the exact original Hybrid components, verifies them against existing published country/admin/hex counts, adds restricted service fields, and writes a separate `hex-walking-hybrid-<key>.pmtiles`. `regions.json` is published last and its previous version is backed up. Existing routes, rasters, PMTiles, model inputs, plots and statistics are preserved. Fine population summaries and original components are cached for reruns. The old raw `pop_walk_*` diagnostics remain in the data but do not define the active walking model.

The remaining sections document the unchanged routing method and the historical display implementation. See [the earlier audit](audits/WALKING_AUDIT.md) for numerical routing evidence and the resolved rectangular-footprint bug.

Optional extension of the existing Africa pipeline and UI. Default `check` / `run` keep the existing models;
`--walking` adds real offline outputs. No new browser pathfinding or invented coverage values. With older UI
data the overlay is disabled. Accessibility controls live only under Layers → Overlays → Water accessibility; the original model selector is preserved.

## Files

Created: `ui_pipeline/src/ui_pipeline/walking.py`, `walking_pipeline.py`, `walking_population.py`,
`walking_report.py`; `ui_pipeline/tests/test_walking.py`; `ui_pipeline/slurm/walking.sbatch`;
`ui_pipeline/map_fs2019_export.js`; `ui_pipeline/src/ui_pipeline/map_walking_2020.json`; this runbook; `ui/scripts/verify-walking.ts`.

Modified: `ui_pipeline/src/ui_pipeline/catalog.py`, `cli.py`, `jmp.py`, `pipeline.py`, `raster.py`;
`ui_pipeline/pyproject.toml`, `ui_pipeline/README.md`; `ui/index.html`, `ui/package.json`, `ui/README.md`;
`ui/src/data.ts`, `layers.ts`, `main.ts`, `stats.ts`. The local ignored `ui/public/data` symlink points at the
existing `data/derived/ui/africa` output. The input is validated and real walking datasets and comparisons exist. The earlier preflight-only status below is historical.

## Verified existing input (2026-11-17)

The pipeline preferentially uses the existing download, unchanged:

```
$WATER_DATA/accessibility/map_fs2019/2020_walking_only_friction_surface.geotiff
```

Here `WATER_DATA=/work/courses/dslab/team-02/morris/eawag-water/data`. The original ZIP remains alongside it.
No new Earth Engine export, rename, reprojection or sidecar beside this download is required.
The packaged [provenance manifest](src/ui_pipeline/map_walking_2020.json) records the exact product identity,
SHA-256, byte count, ZIP member CRC, source links, units evidence and relationship to the Earth Engine asset.
Preflight hashes the file and rejects an altered/unrecognized download instead of guessing from its name.

Observed GeoTIFF metadata:

| Property | Observed value |
|---|---|
| Size / type | 43,200 × 17,400; one Float32 band |
| CRS / pixels | EPSG:4326; north-up 1/120° (30 arcseconds) |
| Bounds | longitude −180…180; latitude −60…85 |
| NoData / scale / offset | −9999 / 1 / 0 |
| Storage | 512×512 tiled, DEFLATE; overviews 2, 4, 8, 16 |
| Embedded band name / units | Neither is present |
| Embedded statistics (not a fresh full scan) | min 0.012000000104308; max 87.307472229004 |
| Integrity | 725,995,281 bytes; CRC32 `dccc7932` matches the ZIP member |
| SHA-256 | `5bf1462c43556622311b42efce77f2957693217aa44aa1ca1e65013452596d97` |

The [MAP publisher page](https://malariaatlas.org/project-resources/accessibility-to-healthcare/)
links its walking friction product as related to the **2020 publication**. Its
[CSW record](https://data.malariaatlas.org/geoserver/ows?service=CSW&version=2.0.2&request=GetRecordById&id=Explorer:2020_walking_only_friction_surface&elementSetName=full)
explicitly identifies **nominal year 2019**, **minutes per metre**, and walking-only transport.
The [publisher's reference script](https://malariaatlas.org/wp-content/uploads/2022/11/R_generic_accessibilty_mapping_script_2020-1.txt)
names the walking input `friction_surface_2019_v51_walking_only.tif`. These establish the product/publication
correspondence with the
[Earth Engine 2019 v5.1 walking asset](https://developers.google.com/earth-engine/datasets/catalog/projects_malariaatlasproject_assets_accessibility_friction_surface_2019_v5_1_walking_only);
the global bounds, resolution and extrema also agree. **Pixel-for-pixel equality with Earth Engine was not
verified.** Metadata retains `Explorer:2020_walking_only_friction_surface` as the actual input product, with
Earth Engine recorded only as the related asset. This is not a different nominal-2020 terrain dataset relabelled
as 2019, and is not the precomputed healthcare travel-time product.

The publisher's water cost allows swimming/wetland travel at 1 km/h (0.06 min/m); an ocean sample confirms
that water is not necessarily NoData. The existing explicit GHS-SMOD open-water barrier therefore remains
necessary for this walking-to-water-collection proxy. Source attribution: Weiss et al., *Global maps of travel
time to healthcare facilities*, Nature Medicine (2020), CC BY 4.0.

Preflight checks hash, native grid, scale/offset, coverage plus halo, and 25 deterministic small raster windows.
It does not run routing. All read friction values are checked again during the tiled routing pass.
For another environment lacking this direct download, the earlier
[Earth Engine export script](map_fs2019_export.js) remains an optional fallback, writing
`2019_v5_1_walking_only.tif` and its printed `.json` provenance in the same directory. The direct download takes
precedence if both exist. Future publisher revisions need a new provenance review, not a silent hash update.

## Computation and eligibility

- `walking.py`: multi-source Dijkstra on an implicit eight-neighbour grid. An edge costs
  `(friction[p] + friction[q]) / 2 × WGS84-geodesic-centre-distance(p, q)`. East-west distances vary by latitude;
  diagonals have their actual geodesic length. The graph is undirected: round trip = twice one way. Costs over
  **15 minutes** are never queued. Positive costs ensure Dijkstra is exact on this discrete graph.
- Source locations are assigned to containing native MAP pixels, initialized to zero, with no snapping over
  water/nodata. Every HRSL pixel samples its containing native MAP cell. Thus the entire source pixel is in
  reach and within-cell travel is unresolved. At a 15-minute threshold this ~1 km discretization is a substantial
  limitation; it is not 30 m travel-time precision merely because the weights come from HRSL.
- Native 256×256 core tiles carry halos of
  `floor(15 / (0.01199 × minimum_geodesic_edge_metres)) + 1` cells, using the minimum distance over the input
  latitude range. The conservative friction lower bound is checked against actual values. Any admissible path
  has fewer edges than this bound, so every path to a core cell, including paths that leave and re-enter a tile,
  and every contributing source lie inside its halo. The routing graph never uses H3 or national boundaries.
- Masked nodata is impassable; unexpected unmasked nonfinite values or values outside the published walking range fail the run.
  **GHS-SMOD 2025 class 10 (open water)**, already present in this project, is reprojected with nearest-neighbour
  sampling to the native MAP grid and is an explicit barrier. Missing SMOD is unclassified. Diagonal movement
  requires both intervening orthogonal pixels to be traversable. Water masks are coarse: narrow waterways may
  be missed and real bridges/causeways may be blocked. No implicit ferries or water-body crossings are added.
- Eligible points are merged `kept` records in `layer == access_point` with types `drinking_water_point`,
  `water_point`, `water_tap`, `water_well`, `spring`, or `other_with_drinking_water`; `fountain` requires
  `potable` yes/conditional because its schema says use is unstated. Known non-functional points, conflicting
  functionality, and explicitly non-potable/conflicting potability are excluded. Seasonal and unstated status
  are accepted. Wells and springs with unknown potability remain eligible: this is geographic collection access,
  **not a claim of improved or safe water**. `jmp_class` does not gate eligibility.
- All infrastructure is excluded, including towers, tanks, works, covered/open reservoirs and spring boxes.
  A spring box protects a source but does not establish a public collection outlet. This intentionally differs
  from v1/v2's existing assumption. No existing model's eligibility or settings change.
- The source read has a spatial filter plus `kept`; it has no country filter. Points across African borders or
  outside the reporting area can contribute if present in the merged input. Missing cross-border records cannot
  be inferred. Source audit counts by type, status, potability and JMP class, plus blocked source pixels, are
  written to the completion manifest and `regions.json → meta.walking`.

## Population accounting and comparison

HRSL is read in the existing 1-degree windows. Positive pixel values (float32, like the existing HRSL pass) are
assigned at their centres to the same rasterized admin regions and to **res-9 H3 → res-6 parents**, exactly the
existing population hierarchy. Do not substitute direct res-6 indexing: its pixel allocation can differ.

Each `(res-6 cell, region)` row stores additive float64 counts:

| Field | Meaning |
|---|---|
| `pop_walk_total` | All positive HRSL population inside the regions, including unknown friction |
| `pop_walk_covered` | Within 15 minutes one way |
| `pop_walk_uncovered` | Total minus covered, including unclassified locations |
| `pop_walk_unknown` | Missing friction/SMOD classification; a subset of uncovered |

`coverage = Σcovered / Σtotal`, never the mean of local percentages. Classified beyond-threshold/unreachable
population is `uncovered − unknown`. The panel shows unclassified counts separately: they are **not** asserted
to require a long walk. Coverage is a lower bound if unknown is nonzero. Open-water population has no modelled
route. Missing HRSL population (notably the existing Morocco/Sudan/Somalia gaps) is not zero real population:
zero denominators display no estimate. Compare the existing GHS-POP layer to inspect HRSL completeness.

Every HRSL window checks grouped counts against independent direct pixel sums. The resulting table checks
covered + uncovered = total and unknown ≤ uncovered, then joins the existing aggregate table. Its denominator
must agree per `(hex, region)` with the existing model population within float32-cache roundoff (relative
`2e-6`, absolute `0.05` person). Unrounded cache counts are authoritative; browser counts follow the existing
integer rounding convention, with uncovered set to rounded total minus rounded covered. Region/country sums
can differ by a few persons when summing separately rounded display values.

The legacy optional catalogue entry is excluded from the model picker. Layers → Overlays → Water accessibility provides spatial coverage (translucent teal) and population-percentage hexagons, with an independent legend. Hex values reuse the existing population-weighted fields and colour scale; country/admin statistics remain available. Native cells
are aggregated with `max` for display (any covered cell), preserving isolated patches; low-zoom footprints are
therefore conservative display footprints, not fractions of covered area. Statistics always use native cells.
The native coverage raster retains unknown=255; the overlay draws only covered=1. Radius selections do not
compute or claim walking statistics.

`walking-jmp.csv`, `.svg` and `.png` compare all available country estimates, using the existing `jmp.read`
latest-year extraction from the JMP 2025 workbook. Both at-least-basic and **`lim_t`** appear, with ISO2 labels,
country names, years, counts, unknown shares and differences for inspecting outliers. Missing estimates remain
missing. The limited-service percentage uses a denominator containing only countries with a reported `lim_t`.
No national JMP values are inserted into regional stats. The figures are descriptive comparisons, not an
equality target: JMP counts household use, on-premises access, improved sources, and queueing; this proxy counts
walking geography to mapped points. Mapping completeness, private/public access, seasonal functionality, source
eligibility, raster resolution, coarse water barriers, HRSL gaps, and different source/population/JMP years can
all drive differences. The model includes neither queuing nor source capacity; MAP's 2019 terrain/transport
representation and GHS-SMOD 2025 may also disagree.

## Run on ETH / locally

From this repository root, using the existing full project conda environment (already available here):

```bash
export WALKING_ENV_PREFIX=/work/courses/dslab/team-02/morris/miniforge3/envs/eawag-water
export PATH="$WALKING_ENV_PREFIX/bin:$PATH"
export PYTHONPATH="$PWD/water_core/src:$PWD/ui_pipeline/src${PYTHONPATH:+:$PYTHONPATH}"
export WATER_DATA="$PWD/data"
export WATER_AREA=africa
export UI_WORKERS=4
python -m pytest ui_pipeline/tests water_core/tests -q
python -m ui_pipeline check --area africa --walking

# Only after the check passes and inputs/resource estimates have been reviewed:
mkdir -p logs
sbatch --partition=jobs --account=dslab_jobs --cpus-per-task=4 --mem=24G \
  --output='logs/%x-%j.out' ui_pipeline/slurm/walking.sbatch

# Same full pipeline on a suitably sized non-SLURM machine:
python -m ui_pipeline run --area africa --walking

# Replot the exact country CSV without rerunning pathfinding:
python -m ui_pipeline.walking_report "$WATER_DATA/derived/ui/africa"
```

The job uses **partition `jobs`, account `dslab_jobs`, 4 CPUs, 24 GiB and a 4-hour time limit**.
It always uses `/work/courses/dslab/team-02/morris/miniforge3/envs/eawag-water` and this checkout's `data/`.
It never sources the shared Micromamba configuration or uses Ulysse's data. Submit from this repository root;
do not use the generic `slurm/submit.sh`. The tested account replaces `dslab_cpu`, which previously imposed
an insufficient 4 GB allowance. BLAS/OpenMP/GDAL threads are capped at one per worker and tippecanoe at four.

Measured preflight geometry: 109,228,710 core native pixels, approximately 1,680 core tiles, and a conservative
16-pixel halo (minimum edge length over the global input). Preflight budgets **at least 16 GiB RAM and 14 GiB
free disk**; 24 GiB requested RAM leaves headroom for the existing full UI models. The 693 MiB input stays tiled;
no global graph is built. These are conservative engineering budgets, not measured full-run maxima. The
4-hour limit is not a runtime prediction. Preflight checks the actual SLURM memory/CPU allocation again on the
compute node. The shared filesystem's free-space check does not establish a user's separate quota.

Reruns reuse fingerprinted per-tile `.npz` and per-HRSL-window parquet files under
`derived/ui/cache/africa/walking/<key>/`. Fingerprints include raster dependencies of the HRSL VRT, input file
sizes/mtime/path, provenance, algorithm source and relevant H3/window settings. Changing inputs or methods
creates a new cache directory. Interrupted writes are atomic; incomplete runs can resume with the same command.
The job holds a nonblocking `flock` on `derived/ui/cache/africa/walking.lock`, preventing concurrent walking
writers. Do not run an ordinary UI build concurrently. Progress counts are logged at least every 30 seconds
when windows complete, and at phase boundaries. A killed worker's partial file is never treated as a completed
cache. Resubmitting the same job reuses completed routing/HRSL windows. No caches are deleted by this extension.
The existing base-model/tile stages can be repeated on recovery; individual archives are atomic and
`regions.json` now publishes last, after all tile archives are ready. Publication of the complete directory is
not transactional; avoid serving the bundle during regeneration if uninterrupted snapshot consistency is needed.

The completion manifest, native `coverage.tif` (0/1/255), capped `one_way_minutes.tif` (minutes ≤15, -1 for
beyond/no route, -9999 for unknown), and full-precision `stats.parquet` stay in the cache. UI output includes a
content-keyed `walking-<key>.pmtiles`, updated existing hex tiles / regional stats and comparison files. All are
under gitignored `data/`; keep a custom `WATER_DATA` outside version control too.

Run the existing UI (Node and npm required):

```bash
cd ui
# This session's temporary validation runtime, if Node is not already on PATH:
export PATH="/tmp/eawag-node/bin:$PATH"
npm ci
npm run verify:walking
mkdir -p public
ln -sfn "$WATER_DATA/derived/ui/africa" public/data
npm run dev -- --host 127.0.0.1       # http://localhost:5173
# Or npm run build && npm run preview -- --host 127.0.0.1
```

No Africa-wide routing should be run before the friction input is present and preflight passes. The automated
tests use small synthetic files, including variable friction, multiple sources, barriers, exact thresholds,
latitude-dependent distances, tile seams, foreign-country sources, direct raster totals, all H3 resolutions,
unknown coverage, missing JMP, cache reuse and transparent overlay rendering. They do not substitute synthetic
outputs for Africa data. The original preflight note below predates the completed full job and subsequent display audit.

Historical preflight validation on 2026-11-17 (before job 4292): real-input walking preflight passed; 56 Python tests passed (including checksum rejection,
cached routing restart, 24 GiB acceptance / 4 GiB rejection and CPU-allocation checks); UI verification and
TypeScript checking passed. Three additional 256×256 real-data routing/water-mask checks near Nairobi, Lagos
and Cairo passed using temporary files only (0.05–0.24 seconds per tile for routing/masking, excluding input
point reads). Those timings do not predict the full pipeline's I/O, HRSL or tile-generation runtime. The existing
56-country UI bundle was not regenerated, and no SLURM job was submitted.
