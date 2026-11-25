# Existing UI: local setup and download checklist

Inspected `ui/README.md`, `ui/package.json`, `ui/vite.config.ts`, UI data/worker/layer
loaders and `ui_pipeline` README/configuration. Paths below use `WATER_DATA=$PWD/data`
from the repository root. No data was downloaded and no UI source was modified.

## Download from Google Drive: fastest route

Obtain Ulysse's **complete latest hybrid-v2 Africa UI output bundle**, preserving
its directory structure. The repository does not contain a Drive URL or file
manifest, so actual Drive folder/archive names and availability cannot be verified.
The exact required extracted destination filenames are:

```text
data/derived/ui/africa/regions.json
data/derived/ui/africa/water.pmtiles
data/derived/ui/africa/hex.pmtiles
data/derived/ui/africa/regions.pmtiles
data/derived/ui/africa/population.pmtiles
data/derived/ui/africa/smod.pmtiles
data/derived/ui/africa/chunks/<id>.bin.gz
```

Download **every chunk listed in `regions.json` → `meta.chunks`**. The exact IDs
are dataset-dependent and cannot be enumerated until that JSON is available.
These files must come from the same run; the latest UI expects `meta.layers`,
`meta.hybrid` and `meta.jmp_source`. An older UI bundle may be incompatible.
The pipeline README estimates about 700 MB total. All are absent here.

The browser reads these through `ui/public/data/` as `data/<filename>`, loading
PMTiles with HTTP range requests. Raw Parquet, the population ZIP, raster sources
and the JMP workbook are **not required to serve this prebuilt bundle**. Internet
access is needed for external basemaps/styles/fonts.

## Launch

Install Node.js 22.12+ with npm on your local machine (neither exists in this
workspace). From the repository root, after obtaining the bundle:

```bash
export WATER_DATA="$PWD/data"
cd ui
npm ci
mkdir -p public
ln -s "$WATER_DATA/derived/ui/africa" public/data
npm run dev -- --host 127.0.0.1
```

Open **http://localhost:5173**. The symlink command assumes `public/data` does not
already exist; retain any existing data directory. These are setup instructions,
not changes applied to Ulysse's folders during this task. For a build:
`npm run build`, then `npm run preview -- --host 127.0.0.1` (port 4173).
Building copies the data into `dist/`, so allow space for another bundle copy.

## Inputs needed only if rebuilding UI data later

Do not download these merely to view the UI. The pipeline expects, relative to
`$WATER_DATA` (default repository `data/`):

| Input | Exact path |
|---|---|
| Merged kept water records | `derived/merged/features/africa/drinking_water.parquet`, falling back to `derived/merged/features/world/drinking_water.parquet` |
| Administrative regions | `derived/regions/africa.parquet`, falling back to `derived/regions/world.parquet` |
| HRSL population | `population/hrsl/hrsl_general-latest.vrt` **and every referenced COG**, retaining `v1/`, `v1.5/` relative paths |
| GHS-SMOD | `population/ghsl/smod/GHS_SMOD_E2025_GLOBE_R2023A_54009_1000_V2_0.tif` |
| GHS-POP | `population/ghsl/pop/GHS_POP_E2025_GLOBE_R2023A_4326_30ss_V1_0.tif` |
| JMP | `jmp/JMP_WASH_HH_2025_by_country.xlsx` (sheet `wat`) |
| Optional country names | `population/worldbank_population.csv` |

Exact HRSL COG filenames require the VRT, which is absent. The local
`data/reference/osm_world_drinking_water.parquet` is an OSM reference, not the merged
water input above. `data/reference/facebook_population.zip` is not the expected VRT
layout. Pipeline cache files are not browser dependencies.

If rebuilding is later authorized, use the unchanged root `environment.yml`:

```bash
conda env create -f environment.yml
conda activate eawag-water
pip install --no-deps -e water_core -e osm_pipeline -e merge_pipeline -e ui_pipeline
python -m ui_pipeline check --area africa
```

This requires Python 3.12, tippecanoe (at least 2.17), rasterio, h3 v4, Pillow,
openpyxl and pycountry in addition to shared dependencies. No expensive pipeline
run is needed or performed for local viewing.
