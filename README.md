# A global geospatial database of drinking-water infrastructure

One harmonised dataset of over 4 million drinking-water points and supply infrastructure, built from OpenStreetMap,
WPdx and mWater. On top of it: models of access to drinking water and an interactive map that sets them next to
JMP 2025.

Mohamed Bouhamed\*, Ulysse McConnell\*, Aulia Kharis Rakhmasari\*, Morris Zwick\* (ETH Zurich); supervised by
Karrin Gallandat (Eawag), Linda See (IIASA) and Valentina Boeva (ETH AI Center). \*Equal contribution.
ETH Zurich Data Science Lab 2026.

![The interactive map: hybrid access model by admin region, with JMP 2025 and the service ladder for the selection](docs/ui_water_map.png)

## Why

Universal access to drinking water is a UN Sustainable Development Goal, but it is mostly monitored through
national household surveys. The WHO/UNICEF Joint Monitoring Programme (JMP) reports *how many* people have access,
not *which water points* serve them, so local service gaps stay invisible. Point-level records exist, but they are
scattered across government, NGO and community platforms, each covering certain regions, with its own format and
mapping conventions.

We bring these records together and model access at the level of individual water points:

- **Consolidated dataset.** OSM, WPdx and mWater records in one schema aligned with the JMP service ladder and the
  WHO classification, deduplicated within and across sources. Missing attributes of mWater records are filled from
  their field photos by a vision-language model.
- **Access models.** Population (HRSL, 30 m) assigned to water points: *nearest point* (v1), *hybrid* (v2: JMP
  on-premises piped water downscaled to settlement density, plus mapped points within a 30-minute round trip) and
  its *walking-adjusted* variant (walking times on the MAP friction surface). Exposure of water points and people to
  natural hazards (ThinkHazard!).
- **Interactive map.** A static web map comparing the models with JMP at hexagon, admin-region and country level,
  with the water points, their records and photo checks.

## Pipeline

![Pipeline overview](artifacts/figs/pipeline-overview/pipeline_overview.png)

Each source is cleaned into the shared schema (1), the sources are merged and cross-source duplicates flagged (2),
models are computed from the merged table and external data (3), and everything is pre-tiled for the map (4).

| Folder | Role |
|---|---|
| `water_core/` | shared by every pipeline: the output schema (`schema`, `columns`), drinking-water and WHO vocabularies, study areas and data layout (`config`), admin regions, deduplication |
| `osm_pipeline/` | (1) OpenStreetMap: rule-based classification of OSM tags; also builds the admin regions ([README](osm_pipeline/README.md)) |
| `merge_pipeline/` | (2) links the sources' datasets into one table, flagging cross-source duplicates ([README](merge_pipeline/README.md)) |
| `ui_pipeline/` | (3) access models, hazard and photo layers, aggregated with population (HRSL, GHS-POP), settlement (GHS-SMOD) and JMP to points, hexagons and regions ([README](ui_pipeline/README.md)) |
| `ui/` | (4) the static map (Vite, MapLibre, PMTiles), no backend ([README](ui/README.md)) |
| `artifacts/` | the report's figures and tables, each rebuilt by a script ([README](artifacts/README.md)) |
| `slurm/` | cluster setup and submission; job scripts live in `<pipeline>/slurm/` |

The WPdx and mWater datasets are prepared outside this repo and dropped in as
`derived/<source>/features/world/drinking_water.parquet` (see [Adding a dataset](#adding-a-dataset)).

## Quick start

Locally:

```bash
conda env create -f environment.yml && conda activate eawag-water
pip install --no-deps -e water_core -e osm_pipeline -e merge_pipeline -e ui_pipeline
export WATER_DATA=/path/to/data    # see Data layout
pytest && ruff format . && ruff check .
```

Each pipeline has a `check` preflight and a `run` command per area (`dach`, `africa`, `south_america`, `world`),
e.g. `python -m merge_pipeline run --area world`. To view the map, see [ui/README.md](ui/README.md):

```bash
cd ui && npm ci
ln -sfn "$WATER_DATA/derived/ui/africa" public/data
npm run dev                        # http://localhost:5173
```

On the student cluster, once:

```bash
git clone https://github.com/auliakharis/eawag-water && cd eawag-water
$EDITOR slurm/config.sh            # WATER_DATA, OSM_PBF (planet file), account
bash slurm/setup_env.sh            # micromamba env in /scratch/users/$USER/micromamba (~2 GB)
source slurm/config.sh && mkdir -p $WATER_DATA/land-polygons && cd $WATER_DATA/land-polygons \
  && curl -fLO https://osmdata.openstreetmap.de/download/simplified-land-polygons-complete-3857.zip \
  && unzip simplified-land-polygons-complete-3857.zip && cd -
```

then, from the repo root, one job per step:

```bash
bash slurm/submit.sh osm_pipeline/slurm/pipeline.sbatch
bash slurm/submit.sh merge_pipeline/slurm/pipeline.sbatch   # once the sources' datasets are in place
bash slurm/submit.sh ui_pipeline/slurm/pipeline.sbatch      # once the merged table is in place
squeue --me                        # logs in logs/<job>-<id>.out
```

`submit.sh` runs the pipeline's `check` before submitting and the job repeats it on the compute node, so a missing
file or a full disk fails in seconds, not hours. Budget: `courses`; disk: `space`.

## Data layout (`$WATER_DATA`)

```
derived/regions/<area>.parquet                          admin regions (osm_pipeline, used by every source)
derived/<source>/features/<area>/drinking_water.parquet one dataset per source
derived/<source>/cache/                                 the source's intermediates (safe to delete)
derived/merged/features/<area>/drinking_water.parquet   every source in one table, cross-source duplicates flagged
derived/merged/features/<area>/candidates.parquet       cross-source pairs to review
derived/ui/<area>/                                      tiles and statistics of the map
outputs/<source>/<area>/<category>/                     files for review
population/hrsl/, population/ghsl/{smod,pop}/           HRSL, GHS-POP and GHS-SMOD (input of ui_pipeline)
jmp/JMP_WASH_HH_2025_by_country.xlsx                    JMP 2025 country file (input of ui_pipeline)
```

## Output schema

Every source writes the same table (`water_core.schema`), one row per candidate record, excluded ones included;
`python -m osm_pipeline schema` prints it in full. `Table.conform` checks every column's vocabulary and format
before each write.

- **identity**: `source`, `feature_id` (`<source>:<id>`, unique across sources), `name`, `observed` (survey or
  check date, ISO 8601), `feature_type` (our object taxonomy, shared by all sources), `layer`
- **attributes**: `potable`, `jmp_source`, `jmp_class` (JMP 2017), `who_source`, `who_intake`, `who_abstraction`,
  `who_treatment`, `who_distribution`, `who_household` (WHO template codes), `availability`, `evidence`; each also
  takes `undetermined` (not stated), `conflicting` or `not_applicable`
- **location**: `country`, `region`, `lon`, `lat`, geometry (WGS84)
- **status**: `kept`, `included`, `reason`, `duplicate_of`, `dup_rule`
- **source**: `raw` (the record as the source states it, JSON) and the source's own columns

Attributes come only from what a record states and from its feature type's definition, resolved the same way for
every source (`water_core.drinking_water.attributes`): stated sources resolve to the most specific one, or
`conflicting`, which gives the JMP class and the WHO codes it implies.

The analysis set is `kept` (included and not a duplicate); for strict drinking water add `potable == "yes"`.
Duplicates within a source: same-type records overlapping or within 5 m. Across sources: a kept record joins the
nearest record of a better-ranked source within 10 m ([merge_pipeline](merge_pipeline/README.md#rules-configpy-water_coredrinking_watermatch_group)).

## Adding a dataset

A folder `<name>_pipeline/` with its own `pyproject.toml` (depending on `water_core`) and a
`python -m <name>_pipeline check` preflight. Per record it states a `FeatureType` (e.g. WPdx tapstand →
`water_tap`; add a type when none fits) and the sources, WHO codes, potability and availability its fields state
(`undetermined` otherwise); `water_core` does the rest:

```python
from water_core import dataset, regions
from water_core.columns import Column, Table
from water_core.config import Data
from water_core.drinking_water import DEDUP, NAME, attributes
from water_core.schema import DrinkingWater


class WpdxColumns(Table, group="source"):
    status_clean = Column("str", "WPdx functionality status as published")


class WpdxDrinkingWater(WpdxColumns, DrinkingWater):
    pass


row = {"source": "wpdx", "feature_id": f"wpdx:{r.wpdx_id}", "observed": r.report_date[:10], "name": None,
       "feature_type": ft, "layer": ft.layer, "included": True, "reason": None, "raw": json.dumps(fields),
       **attributes(ft, stated_sources, who_codes, availability=status, evidence={...})}  # fmt: skip
gdf = dataset.finish(gdf, WpdxDrinkingWater, regions.read(area), DEDUP)  # location, dedup, kept, validation
gdf.to_parquet(Data.from_env().features("wpdx", area, NAME))
```

The pipeline removes its own duplicates and writes `derived/<name>/features/world/drinking_water.parquet`;
add the source to `merge_pipeline`'s rank (`config.SOURCES`) and the merge picks it up.

## License

[MIT](LICENSE)
