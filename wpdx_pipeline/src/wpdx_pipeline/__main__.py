"""python -m wpdx_pipeline [-v] COMMAND [options]; paths default to $WATER_DATA (water_core.config.Data)

check  input CSV, admin regions, writable folders, free space (seconds)
run    WPdx-Basic CSV -> derived/wpdx/features/world/drinking_water.parquet, every record validated (~10 min, ~3.5 GB)
audit  statistics, harmonization and modelling-assumption tables (CSV, LaTeX) of the harmonized output (~2 min)
"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import duckdb

from water_core.config import Data
from water_core.drinking_water import NAME

SOURCE = "wpdx"
INPUT = "raw/wpdx/wpdx_basic_global.csv"  # under $WATER_DATA (README: acquisition)
GB = 2**30


def problems(input_path: Path, regions: Path, output: Path, folders: list[Path]) -> list[str]:
    out = []
    if not input_path.is_file():
        out.append(f"input CSV not found: {input_path} (see wpdx_pipeline/README.md)")
    else:
        header = duckdb.read_csv(str(input_path), header=True, all_varchar=True).columns
        names = {h.removeprefix("#") for h in header}
        if missing := [n for n in ("lat_deg", "lon_deg") if n not in names]:
            out.append(f"{input_path} lacks columns {missing}")
        if not names & {"row_id", "wpdx_id"}:
            out.append(f"{input_path} has neither row_id (WPdx-Basic) nor wpdx_id (WPdx+)")
    if not regions.is_file():
        out.append(f"admin regions not found: {regions} (built by osm_pipeline)")
    if output.exists():
        out.append(f"output exists and is never overwritten: {output}; move or delete it first")
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=folder):
                pass
        except OSError as e:
            out.append(f"{folder} is not writable: {e}")
    if input_path.is_file() and (free := shutil.disk_usage(output.parent).free) < 3 * GB:
        out.append(f"{output.parent} has {free / GB:.1f} GB free, needs ~3 GB (output and DuckDB spill)")
    return out


def main() -> None:
    p = argparse.ArgumentParser(
        prog="wpdx_pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("command", choices=["check", "run", "audit"])
    p.add_argument("--input", type=Path, help=f"WPdx CSV (default: $WATER_DATA/{INPUT})")
    p.add_argument("--output", type=Path, help="harmonized GeoParquet (default: derived/wpdx/features/world/...)")
    p.add_argument("--regions", type=Path, help="shared admin regions (default: derived/regions/world.parquet)")
    p.add_argument("--id-column", help="normalized identifier column; requires complete, unique values")
    p.add_argument("--out", type=Path, help="folder of validation report and audit tables (default: outputs/wpdx/...)")
    a = p.parse_args()
    data = Data.from_env()
    input_path = a.input or data.root / INPUT
    output = a.output or data.features(SOURCE, "world", NAME)
    regions = a.regions or data.regions("world")
    out = a.out or data.outputs(SOURCE, "world", NAME)
    spill = data.derived(SOURCE) / "cache"
    print(f"data {data.root}; input {input_path}; regions {regions}; output {output}; reports {out}")
    if a.command == "audit":
        from .audit_wpdx import audit

        audit(output, input_path, out)
        return
    if issues := problems(input_path, regions, output, [output.parent, out, spill]):
        for issue in issues:
            print("ERROR:", issue, file=sys.stderr)
        sys.exit(2)
    if a.command == "check":
        print("all checks passed")
        return
    from .convert_wpdx import run

    run(input_path, output, regions, out / "validation.md", spill, id_column=a.id_column)


if __name__ == "__main__":
    main()
