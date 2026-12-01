# EAWAG geospatial water database

Drinking-water features (access points + supply infrastructure) from several datasets, one extraction pipeline per
dataset, all writing the same schema so they can be combined.

| Folder | Role |
|---|---|
| `water_core/` | shared by every pipeline: **`schema`** (the output tables, every column), built with `columns` (`Column`, `Table`, `Marker`) from the vocabularies `drinking_water` (feature types, sources and JMP, potable, availability; `attributes`; dedup rules) and `who` (WHO template); finishing a dataset (`dataset`), study areas and data layout (`config`), admin regions (`regions`), duplicate detection (`dedup`), helpers (`utils`) |
| `osm_pipeline/` | OpenStreetMap: rule-based classification of OSM tags; also builds the shared admin regions ([README](osm_pipeline/README.md)) |
| `merge_pipeline/` | links the sources' datasets into one table, flagging duplicates across sources ([README](merge_pipeline/README.md)) |
| `ui_pipeline/` | pre-tiles and aggregates the merged table with population (HRSL, GHS-POP), settlement (GHS-SMOD) and JMP for the map: points, hexagons, regions, and the layers (access models v1, hybrid v2 and its walking-adjusted variant, JMP, natural hazards, photo checks, context) ([README](ui_pipeline/README.md)) |
| `ui/` | static map (Vite, MapLibre, PMTiles) reading `ui_pipeline`'s output ([README](ui/README.md)) |
| `slurm/` | cluster setup and submission, shared by all pipelines; job scripts live in `<pipeline>/slurm/` |

## Data layout (`$WATER_DATA`)

```
derived/regions/<area>.parquet                      admin regions (built by osm_pipeline, used by every source)
derived/<source>/features/<area>/<category>.parquet  ← the result, one per source
derived/merged/features/<area>/drinking_water.parquet  every source in one table, cross-source duplicates flagged
derived/merged/features/<area>/candidates.parquet      cross-source pairs to review (merge_pipeline)
derived/ui/<area>/                                   tiles and stats of the map (ui_pipeline)
population/hrsl/                                     HRSL population COGs + VRT (input of ui_pipeline)
population/ghsl/{smod,pop}/                          GHS-SMOD and GHS-POP 2025 (input of ui_pipeline)
jmp/JMP_WASH_HH_2025_by_country.xlsx                 JMP 2025 country file (input of ui_pipeline)
derived/<source>/cache/                              the source's intermediates (safe to delete)
outputs/<source>/<area>/<category>/                  files for review
```

Areas (`water_core.config.AREAS`): `dach`, `africa`, `south_america`, `world`.

## Output schema

Tables are classes of typed `Column`s, one per group (`water_core.schema`): `Record` (identity, location, status,
raw record, geometry: shared by every dataset) → `DrinkingWater` (type and attributes) → e.g. `OsmDrinkingWater`
(`osm_pipeline.schema`: the source's own columns). `Table.conform` rejects missing columns and values outside a
column's vocabulary or format, and checks across columns (id prefixed with its source, layer of the type, `kept`)
before every write. One row per candidate, including excluded ones; `python -m osm_pipeline schema` prints the
full table.

- **identity**: `source`, `feature_id` (`<source>:<id>`, unique across sources, so datasets concatenate),
  `name`, `observed` (survey / check date as stated, ISO 8601 as precise as given), `feature_type` (our object
  taxonomy, shared by all sources: neither standard classifies objects), `layer`
- **attributes**: `potable`, `jmp_source`, `jmp_class` (JMP 2017 values only), `who_source`, `who_intake`,
  `who_abstraction`, `who_treatment`, `who_distribution`, `who_household` (WHO template codes only, `A.4;A.11`,
  `D.4/D.5` = one of), `availability`, `evidence`; besides its vocabulary every attribute takes `undetermined` (not
  stated), `conflicting` or `not_applicable`
- **location**: `country`, `region`, `lon`, `lat`
- **status**: `kept`, `included`, `reason`, `duplicate_of`, `dup_rule`
- **source**: `raw` (the record as the source states it, JSON: OSM tags, a survey's fields) and the dataset's own
  columns (OSM: `matched`)
- **geometry**: WGS84

Standard values come from what a record states and from its feature type's definition only, resolved the same way
for every source by `water_core.drinking_water.attributes`: statements about the source (`Source`: a JMP category,
or well / dug well / spring / tank / sand dam, which leave the JMP class open) resolve to the most specific one or
`conflicting`, which gives `jmp_*` and the WHO codes it implies; a feature type adds the WHO codes it is by
definition (a water tower is D.6). Contradicting sources that share a JMP class (borehole or public tap) still give
that class.

Analysis set: `kept` (= `included` and not a duplicate); for strict drinking water add `potable == "yes"`. Region
`area_km2` is land area. Duplicates: same-type records contained in / overlapping an area, or within 5 m
(geodesic); the representative is the area, then the larger one, then the one stating more fields, then the
smallest id. Across sources (`merge_pipeline`): a kept record joins the nearest cluster representative of a
better-ranked source within 10 m (same match group, no chaining through members), else represents one; a second record of one source joins only if it
agrees with the first (same type, not the same survey day).

## Adding a dataset

A folder `<name>_pipeline/` with its own `pyproject.toml` (depending on `water_core`), package and
`python -m <name>_pipeline check` preflight. Per record it states a `FeatureType` (e.g. WPdx tapstand →
`water_tap`, hand pump on a borehole → `water_well`; add a type when none fits), the `Source`s, WHO codes,
potability and availability its fields state (`undetermined` otherwise), and leaves the rest to
`water_core`:

```python
from water_core import dataset, regions
from water_core.columns import Column, Table
from water_core.config import Data
from water_core.drinking_water import DEDUP, NAME, attributes, source
from water_core.schema import DrinkingWater


class WpdxColumns(Table, group="source"):
    status_clean = Column("str", "WPdx functionality status as published")


class WpdxDrinkingWater(WpdxColumns, DrinkingWater):
    pass


# per record: identity, verdict and attributes
row = {"source": "wpdx", "feature_id": f"wpdx:{r.wpdx_id}", "observed": r.report_date[:10], "name": None,
       "feature_type": ft, "layer": ft.layer, "included": True, "reason": None, "raw": json.dumps(fields),
       **attributes(ft, stated_sources, who_codes, availability=status, evidence={...})}  # fmt: skip
# all records (any CRS): location, dedup, kept, validation
gdf = dataset.finish(gdf, WpdxDrinkingWater, regions.read(area), DEDUP)
gdf.to_parquet(Data.from_env().features("wpdx", area, NAME))
```

The source pipeline removes its own duplicates (`DEDUP` above, plus any source-specific rule such as older reports
of one water point) and delivers the world dataset, `derived/<name>/features/world/drinking_water.parquet`.
`merge_pipeline` picks it up and links it to the other sources; add the source to its rank (`config.SOURCES`).

## Running on the student cluster

One-time setup on a login node:

```bash
git clone <repo> && cd eawag-water
$EDITOR slurm/config.sh            # WATER_DATA, OSM_PBF (planet file), account
bash slurm/setup_env.sh            # micromamba + env in /scratch/users/$USER/micromamba (~2 GB), installs every pipeline
source slurm/config.sh && mkdir -p $WATER_DATA/land-polygons && cd $WATER_DATA/land-polygons \
  && curl -fLO https://osmdata.openstreetmap.de/download/simplified-land-polygons-complete-3857.zip \
  && unzip simplified-land-polygons-complete-3857.zip && cd -
```

Run from the repo root:

```bash
bash slurm/submit.sh osm_pipeline/slurm/pipeline.sbatch   # preflight on the login node, then submit
bash slurm/submit.sh merge_pipeline/slurm/pipeline.sbatch  # once the sources' datasets are in place
bash slurm/submit.sh ui_pipeline/slurm/pipeline.sbatch     # once the merged table is in place
squeue --me                        # logs/<job>-<id>.out; max 1 running + 2 queued jobs per node
```

`submit.sh` refuses to submit if the pipeline's `check` fails, and the job repeats the check on the compute node, so
a missing file or full disk costs seconds, not hours. Check your budget with `courses` and disk with `space`.

## Local development

```bash
conda env create -f environment.yml && conda activate eawag-water
pip install --no-deps -e water_core -e osm_pipeline -e merge_pipeline -e ui_pipeline
export WATER_DATA=/path/to/data    # holds the extracts and land-polygons/
pytest && ruff format . && ruff check .    # pytest.ini: tests run from source, no install needed
```
