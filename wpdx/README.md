# Morris — WPDx submission

Run commands from the repository root. Ulysse's UI, pipelines, shared packages,
root configuration and other contributors' files retain their existing layout.
`relocations.json` records every moved path. No datasets were regenerated.

| Essential deliverable | Location |
|---|---|
| Harmonization and audit entry points | `wpdx/scripts/convert_wpdx.py`, `wpdx/scripts/audit_wpdx.py` |
| Mapping rules and schema configuration | `wpdx/scripts/wpdx_mapping.py`, `wpdx/scripts/wpdx_schema.py` |
| Mapping, schema, validation and decisions | `wpdx/docs/` |
| Regression tests | `wpdx/tests/` |
| Current central generated GeoParquet | `data/wpdx_basic.parquet` (local, ignored) |
| Preserved older generated baselines | `data/processed/wpdx_basic.parquet`, `data/processed/wpdx_basic_common.parquet` (local, ignored; not current production exports) |
| Raw input | `data/raw/wpdx/wpdx_basic_global.csv`, `data/raw/wpdx/wpdx_plus_kenya_sample.csv` |
| Shared OSM reference | `data/reference/osm_world_drinking_water.parquet` |
| Generated audit tables and review artifacts | `wpdx/reports/` (local, ignored; authoritative written validation in `wpdx/docs/`) |

Exploratory notebooks, plotting scripts and outputs are under `wpdx/exploratory/`.
They are not prerequisites for conversion or the UI. Keep them out of the essential
submission selection; preserve them in the working repository. Other contributors'
notebooks, scripts and outputs remain where they were. Large datasets stay in the
existing central `data/` tree to preserve consumer paths; distribute them separately
from Git. `data/reference/facebook_population.zip` and the mWater references are
exploration inputs, not WPDx conversion inputs.

## WPDx environment and reproduction

Python 3.12+, DuckDB (tested locally with 2.0.0), and the existing `water_core`
dependencies (GeoPandas, Shapely, pandas, NumPy, SciPy, PyArrow); `pycountry` for
country resolution. Audit additionally uses matplotlib. For a fresh environment:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ./water_core 'duckdb==2.0.0' pycountry matplotlib pytest
```

Lightweight synthetic regressions, with no large dataset reads:

```bash
.venv/bin/python -m unittest wpdx.tests.test_wpdx_issues wpdx.tests.test_wpdx_mapping.SharedMappingTests -q
```

All WPDx tests: `.venv/bin/python -m pytest wpdx/tests` (some also inspect the local
OSM reference). Root pytest defaults remain unchanged and do not discover this suite.

Reproduction command (documented only; not executed during reorganization):

```bash
.venv/bin/python wpdx/scripts/convert_wpdx.py \
  --input data/raw/wpdx/wpdx_basic_global.csv \
  --reference data/reference/osm_world_drinking_water.parquet \
  --regions data/derived/regions/world.parquet \
  --id-column row_id \
  --output data/wpdx_basic.parquet \
  --report wpdx/docs/WPdx_validation.md
.venv/bin/python wpdx/scripts/audit_wpdx.py
```

World administrative boundaries must be supplied for a portable reproduction.
The existing converter also has a cluster-specific fallback, retained unchanged.
The current WPDx artifact is not a replacement for the merged, prebuilt UI bundle.
See [local UI setup](UI_LOCAL_SETUP.md). MAP-FS2019 is not implemented here.

## Reorganization verification (2026-11-17)

- Already on `morris-ui-integration`; merge `85c637c` includes local
  `origin/ulysse-branch`. No merge remained in progress.
- All 103 files tracked by that upstream branch remained byte-for-byte unchanged;
  UI, UI pipeline, OSM pipeline, merge pipeline and water_core match upstream.
- All 13 existing data files retained their size and modification time.
- 20 synthetic unittest checks passed; both CLI `--help` checks passed.
- Python and notebook code cells parse successfully; `git diff --check` passed.
- pytest is absent in the existing virtualenv; reference-dependent tests and
  expensive notebooks/pipelines were not run. Node/npm and the prebuilt UI bundle
  are absent, so browser/build validation remains pending.
- Notebook path changes required refreshing its cross-notebook checksum guard;
  analytical logic and existing cell outputs were retained.
- Changes are uncommitted; nothing was pushed, downloaded or regenerated.
