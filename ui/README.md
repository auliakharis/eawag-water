# ui

Static map of the merged drinking-water records (Vite + TypeScript + MapLibre GL JS + PMTiles + h3-js). No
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

- **Water points** (`water.pmtiles`, from z8): every kept record, coloured by availability, type, JMP class or
  source; filters (source, type, availability, JMP class) apply to the points only. A click shows the attributes,
  the OSM link and the records of other sources merged into it.
- **Hexagons** (`hex.pmtiles`, H3 res 4 / 5 / 6 up to z5 / z7 / z8, fading out by z9): access points per 100 km²
  (so values compare across resolutions), per 1,000 people, infrastructure per 100 km², % of population within
  reach of an access point, % served by access points, % served in total (access points + infrastructure). Always
  the default assumptions.
- **Population** (`population.pmtiles`): HRSL density, opacity slider.
- **Admin outlines** (`regions.pmtiles`).
- **Scenario**: all kept access points, or without `availability == non_functional`: changes the hexagon metrics
  and the stats (counts of points stay the kept ones; the scenario changes which points can serve).
- **Selection** (stats in the sidebar, CSV download): click a country (adm1 from zoom 5, shift-click adds), stats
  from `regions.json`; or radius mode: click a centre and pick 1-50 km, stats computed in the browser from the
  population cells whose centre lies in the circle and the points in it.
- **Assumptions**: radius and capacity per access-point class, and per infrastructure type also on / off (defaults
  from `regions.json` meta, see [../ui_pipeline/README.md](../ui_pipeline/README.md)). When they differ from the
  defaults, a region selection is recomputed exactly in a Web Worker (`worker.ts`, `model.ts`, the same model as
  `ui_pipeline/access.py`) from the chunk files (`chunks/<H3 res-3>.bin.gz`) of its bbox buffered by
  2 (R_ap + R_inf) + R_max + 1 km, the reach of everything its cells depend on. Selections needing more than
  `LIVE_MB` (15 MB; any single country, not all of Africa) of chunks keep the precomputed defaults, with a note.
  The buffer is at least the last distance band (10 km) + 1 km.

Sidebar, top to bottom: selection controls; the selection's stats (headline numbers, charts, then collapsible
details: more figures, point counts by source / availability / JMP class, infrastructure by type, model); collapsible
**Layers**, **Point filters**, **Scenario & assumptions** (closed at first). Open / closed state of each `<details
data-key>` is kept per viewer in `localStorage` (optional). Charts (inline SVG, `charts.ts`), for the selection, the
scenario and, when computed live, the assumptions:

- **Population by access**: one stacked bar: served by access points / by infrastructure / infrastructure in reach
  but full (`within_inf − served_inf`) / no infrastructure in reach, not served (`pop − served_ap − within_inf`;
  includes people near a full access point).
- **Distance to the nearest point**: % of the population whose nearest eligible access point (and nearest enabled
  facility) lies within 100 m … 10 km (`pop_d<m>_*`, log x), the access-point radius marked.
- **Ranking** by % served in total: the adm1 regions of one selected country, else the countries (none for adm1 or
  radius selections); 25 bars, "show all". Precomputed, or the live run's sums per region row when there is one.

Basemap: OpenFreeMap Positron (keyless). The access figures rest on the assumptions shown in the sidebar.

| File | Role |
|---|---|
| `src/main.ts` | map, controls, selection, popups |
| `src/layers.ts` | sources, layers, style expressions |
| `src/data.ts` | `regions.json`, chunks of a selection, worker calls |
| `src/model.ts` | chunk decoding and the access model (mirror of `ui_pipeline/access.py`) |
| `src/worker.ts` | Web Worker: loads chunks, runs the model for a selection, counts points in a circle |
| `src/stats.ts` | stats panel, open state of the sections, CSV |
| `src/charts.ts` | SVG charts: coverage bar, distance curve, ranking |
| `scripts/verify.ts` | TS model vs `regions.json` (`node --experimental-strip-types scripts/verify.ts <data> RW,KE,SZ lng,lat,km`) |
| `src/vocab.ts` | attribute values and colours |
