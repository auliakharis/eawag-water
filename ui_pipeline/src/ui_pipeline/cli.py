"""python -m ui_pipeline [--area AREA] [--paths FILE] [-v] COMMAND

Where the inputs and outputs are: --paths FILE, else $UI_PATHS, else ui_pipeline/paths.yaml.

check  find the merged records, regions and HRSL, tippecanoe, writable folders and free space (seconds)
run    tiles and stats of the area for the map (derived/ui/<area>/)
vlm    only the photo checks (vlm_results.csv -> derived/ui/<area>/vlm/), after a run; seconds
"""

import argparse
import logging
import os
import sys

from water_core.config import AREAS, area

from . import config, paths, pipeline, vlm
from .check import problems

log = logging.getLogger(__name__)


def main() -> None:
    p = argparse.ArgumentParser(prog="ui_pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=["check", "run", "vlm"])
    p.add_argument(
        "--area", default=os.environ.get("WATER_AREA", "dach"), choices=AREAS, help="default: $WATER_AREA or dach"
    )
    p.add_argument("--walking", action="store_true", help="add walking-adjusted Hybrid (Africa only)")
    p.add_argument("--paths", help="YAML of the input and output paths; default: $UI_PATHS or ui_pipeline/paths.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    os.environ.setdefault("GDAL_CACHEMAX", str(config.GDAL_CACHE_MB))  # before GDAL's first read; workers inherit it
    ar = area(a.area)
    where = paths.load(ar, a.paths)
    log.info("area %s, paths %s (root %s): %s", ar.name, where.file, where.root, where.describe())
    if a.command == "vlm":
        inputs = where.inputs
        if missing := [
            f"{k}: {inputs.get(k)}" for k in ("vlm", "water") if not (inputs.get(k) and inputs[k].is_file())
        ]:
            log.error("missing %s (set in %s)", missing, where.file)
            sys.exit(2)
        vlm.write(inputs["vlm"], inputs["water"], ar, where.out)
        return
    issues = problems(where)
    if a.walking:
        from .walking_pipeline import problems as walking_problems

        issues.extend(walking_problems(where, ar))
    if issues:
        for issue in issues:
            log.error(issue)
        sys.exit(2)
    if a.command == "check":
        log.info("all checks passed")
    else:
        pipeline.run(where, ar, include_walking=a.walking)
