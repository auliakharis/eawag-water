# Africa walking accessibility audit — 2026-11-17

The existing `f47c5dcb06` routing and population cache passes this audit **as the documented geographic proxy**. It measures reachability to eligible mapped collection points for the entire HRSL population. It is not JMP basic/limited service and does not incorporate Hybrid's on-premises component. No Hybrid, v1, population, source eligibility, routing, queueing, or capacity assumptions were changed.

## Confirmed errors

1. **Binary-raster NoData collision during tile generation.** `raster.tile` used `dst_nodata=0` for a source whose valid values are 0 (uncovered) and 1 (covered), with 255 as NoData. In the installed GDAL/rasterio stack, reprojection changes valid zero to one to avoid the destination NoData value. This happens with nearest, maximum and average resampling. The native ocean raster near (0°, 0°) is entirely zero, but the original PMTiles tile `8/128/128` is entirely teal. PNG palette transparency and frontend raster opacity correctly rendered those erroneous ones. The rectangular footprint was a display-generation error, not an Africa-wide routing result.
2. **Missing polygon clipping.** The routing extent is intentionally rectangular and includes a halo and cross-border sources. A bounding box used to select output tiles does not clip them to Africa. The display now clips to the existing reporting-region polygons in Web Mercator; the routing domain and numerical counts stay unchanged.
3. **Wrong UI placement.** The optional walking catalogue entry appeared among Models and supported only a spatial overlay checkbox. The original selectable model list is restored by excluding that legacy entry, including for already-generated bundles.

## Fixes

Destination NoData is now 255. Only value 1 gets a translucent teal pixel. Polygon clipping is display-only. Transparent parent tiles are retained when a small island could appear in their children; otherwise clipping at a coarse zoom would incorrectly prune its finer tiles.

`Layers → Overlays → Water accessibility` has two compact modes: 30-minute spatial coverage and HRSL population-covered percentages on the existing hexagon tiles. The percentage mode temporarily hides the active base thematic fill to avoid mixing colour scales; turning it off restores the selected model. Each accessibility mode has its own legend and hex tooltips. Country/admin selection and the existing accessibility/JMP statistics remain available. National JMP values are not represented as admin-region measurements. Radius selections still do not claim walking statistics.

## Numerical evidence

- Every native output pixel was checked: 742,396 covered; 109,156,426 uncovered; zero unknown. Coverage equals finite nonnegative travel time at most 15 minutes; uncovered is -1 and unknown would be -9999. Maximum stored time: 14.999931335 minutes.
- An independent SciPy sparse-graph Dijkstra implementation checked 1,024 interior cells at each of Nairobi, Lagos, Cairo, the Atlantic and Africa's northern edge. All 5,120 classifications match. Maximum travel-time difference is below 0.0000005 minute (float32 storage). Costs independently use mean endpoint friction and WGS84 geodesic distance; diagonal barriers and source eligibility are checked separately.
- Three complete 1-degree HRSL windows (4,338,651 positive population pixels) independently reproduce every cached `(res-6 H3, region)` row. Allocation uses res-9 ancestry, not direct res-6 indexing. The sampled totals are 9,212,276.25 people near Nairobi, 18,171,384.39 near Lagos and 24,079,739.10 near Cairo.
- Every published country/admin total, covered and unknown count matches the rounded full-precision cache rollup. Nine independently decoded existing vector PMTiles samples match at H3 resolutions 4, 5 and 6. Percentages are ratios of population sums, not averages of percentages.
- Existing total: 1,241,479,403.47 HRSL people; covered: 313,689,225.30 (25.27%). This is geographic coverage, not a claim that the remaining population lacks household water.
- Synthetic regression tests cover exact 15-minute inclusion, beyond-threshold exclusion, variable friction, multiple sources, source eligibility, missing friction, barriers, tile seams, cross-border access, population accounting, valid-zero transparency, geographic clipping and subpixel islands.

Audit details are in `walking-africa-audit.json`, `walking-hex-tile-audit.json` and `walking-display-audit.json`. Independent checks are substantial samples, not an independent rerun of every Africa shortest path. Existing limitations remain: ~1 km source cells start at zero; no queueing/capacity; differing Hybrid eligibility; incomplete mapped points and HRSL coverage; coarse water barriers and differing input years.

## Data preservation and regeneration

Only display PMTiles were regenerated from the existing `coverage.tif`. No Africa routing, HRSL accounting, Hybrid computation, vector tiles, comparisons, or input data were regenerated. The original `walking-f47c5dcb06.pmtiles`, raster cache and all other artifacts remain. `regions.json` changes only the overlay pointer/display annotation; exact previous versions are retained as `regions-before-display-*.json`. Numerical country/admin records and totals were compared before publishing.

The repair command is:

```bash
PYTHONPATH=water_core/src:ui_pipeline/src python -m ui_pipeline.walking_overlay data
```

This command uses the current metadata's routing cache and creates a separate `walking-<cache>-display-v3.pmtiles`. It is not the full pipeline command.

Read-only numerical verification (writes only small audit reports):

```bash
PYTHONPATH=water_core/src:ui_pipeline/src python ui_pipeline/audits/audit_walking.py
PYTHONPATH=water_core/src:ui_pipeline/src python ui_pipeline/audits/audit_walking_display.py
cd ui
node_modules/.bin/esbuild scripts/audit-walking-tiles.ts --bundle --platform=node --format=esm --packages=external --outfile=node_modules/.cache/audit-walking-tiles.mjs
node node_modules/.cache/audit-walking-tiles.mjs
npm run verify:walking
```
