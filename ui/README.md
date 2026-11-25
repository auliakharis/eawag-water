# ui

The optional [MAP-FS2019 walking extension](../ui_pipeline/WALKING.md) adds **Walking accessibility (MAP 2019)** to the left model selector. It preserves Hybrid v2 on-premises access and restricts only mapped-point service, using population-weighted coverage within each original H3 res-9 cell. The right panel compares the adjusted result with the same original Hybrid scenario and JMP. There is no standalone accessibility overlay.

Static map of the merged drinking-water records and the access layers built on them (Vite + TypeScript + MapLibre GL JS + PMTiles + h3-js). No
backend: everything is read from `data/` next to `index.html`, the output of `python -m ui_pipeline run --area
<area>` ([../ui_pipeline/README.md](../ui_pipeline/README.md)). The full parquet is never loaded; the browser
reads tiles by HTTP range requests and small JSON / binary files.

```bash
npm ci
ln -sfn "$WATER_DATA/derived/ui/africa" public/data   # gitignored; dev and preview read data/ through it
npm run dev                                           # http://localhost:5173
npm run build && npx vite preview                     # dist/ (http://localhost:4173), type-checked
```

`npm run build` copies `public/` into `dist/`, following the link: `dist/` is self-contained (app + data) and works
from any static server that answers HTTP range requests (`npx vite preview`, `npx serve dist`, nginx, ...).

## What it shows

Three areas, each with one job; both side panels collapse (the map takes their place).

- **Left panel: what the map shows.** One layer at a time from the catalogue (`regions.json` → `meta.layers`, see
  [../ui_pipeline/README.md](../ui_pipeline/README.md#layers-catalogpy)), in two groups: **Models & estimates**
  (ours, combining datasets: hybrid v2, nearest point v1, points per person, HRSL vs GHS-POP; each lists its inputs)
  and **Data** (existing datasets as published: mapped water points, JMP 2025, HRSL, GHS-POP, GHS-SMOD; each lists
  source and resolution). Only the active layer opens a card: metric, scenario (if any), the levels **that metric
  is defined at** (native raster; hexagons: `hex.pmtiles`, H3 res 4 / 5 / 6 up to z5 / z7 / z8, fading out by z9;
  admin 1 / countries: `regions.pmtiles` coloured by feature-state from `regions.json`; JMP and the hybrid's at least
  basic: countries only), opacity, "about", and the layer's own settings (`.lset[data-layer]` in `index.html`, moved
  under the layer while it is active): for v1 its assumptions. Native rasters (HRSL density, GHS-SMOD classes) are
  the layer itself, so nothing covers them.
- **On the map: the Layers button** (bottom left, as in Google Maps): map type (Map: OpenFreeMap Positron;
  Satellite: Esri World Imagery; Terrain: OpenTopoMap, whose own labels replace the basemap's) and overlays, each with
  its settings shown only while it is on: water points (`water.pmtiles`, from z8; colour by availability, type, JMP
  class or source; filters; a click shows the attributes, the OSM link and merged duplicates), admin boundaries.
  Legend top left, zoom top right; bottom right a compass while the map is rotated or tilted (ctrl + drag; a click
  turns it back north and flat).
- **Right panel: the selection and its statistics.** Admin region (click a country, adm1 from zoom 5, shift-click
  adds) or radius; headline value of the active metric (or why it is not defined for this selection); **access
  estimates compared** (models and JMP, badged; JMP's own urban / rural on its row; below country level the hybrid's
  point-based part, JMP none); the active layer's **service ladder** (its country-only parts dropped below country
  level); the distance curve (v1); a **ranking** of the
  sub-regions (adm1 of one country, else countries) by the active metric; collapsible mapped-point counts and
  method; CSV of every metric (all layers, scenarios, total / urban / rural) and field.
- **v1 assumptions** (in the v1 card): radius and capacity per access-point class, and per infrastructure type also
  on / off. When they differ from the defaults, the v1 figures of a selection are recomputed exactly in a Web Worker
  (`worker.ts`, `model.ts`, the same model as `ui_pipeline/access.py`) from the chunk files (`chunks/<H3
  res-3>.bin.gz`) of its bbox buffered by 2 (R_ap + R_inf) + R_max + 1 km. Selections needing more than `LIVE_MB`
  (15 MB; any single country, not all of Africa) of chunks keep the precomputed defaults, with a note. The map and
  the other layers are always precomputed (they offer scenarios instead). Radius selections compute v1 and the point
  counts only.

Below 900 px wide the statistics become a bottom sheet; below 640 px the layer panel slides over the map (closed at
first) and the legend is hidden.

Open / closed state of each `<details data-key>` is kept per viewer in `localStorage` (optional). Charts are inline
SVG (`charts.ts`). All basemaps are keyless; mind their usage terms (Esri World Imagery, OpenTopoMap tile policy).

| File | Role |
|---|---|
| `src/main.ts` | map, controls, selection, popups |
| `src/catalog.ts` | the layer catalogue: metric values, MapLibre expressions, colours, formats |
| `src/layers.ts` | sources and layers (hexagon / region choropleths, overlays, selection) |
| `src/data.ts` | `regions.json`, chunks of a selection, worker calls |
| `src/model.ts` | chunk decoding and the access model (mirror of `ui_pipeline/access.py`) |
| `src/worker.ts` | Web Worker: loads chunks, runs the model for a selection, counts points in a circle |
| `src/stats.ts` | stats panel (comparison table, ladder, ranking, details), open state of the sections, CSV |
| `src/charts.ts` | SVG charts: ladder bar, distance curve, ranking |
| `scripts/verify.ts` | TS model vs `regions.json` (`node --experimental-strip-types scripts/verify.ts <data> RW,KE,SZ lng,lat,km`) |
| `src/vocab.ts` | attribute values and colours |

The [previous display audit](../ui_pipeline/audits/WALKING_AUDIT.md) and corrected raster tiles remain available as historical artifacts. The active walking layer now uses the adjusted Hybrid hexagon statistics.
