"""python -m ui_pipeline [--area AREA] [-v] COMMAND

check  find the merged records, regions and HRSL, tippecanoe, writable folders and free space (seconds)
run    tiles and stats of the area for the map (derived/ui/<area>/)
"""

import argparse
import logging
import os
import sys

from water_core.config import AREAS, Data, area

from . import config, pipeline
from .check import problems

log = logging.getLogger(__name__)


def main() -> None:
    p = argparse.ArgumentParser(prog="ui_pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=["check", "run"])
    p.add_argument(
        "--area", default=os.environ.get("WATER_AREA", "dach"), choices=AREAS, help="default: $WATER_AREA or dach"
    )
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--walking", action="store_true", help="include MAP-FS2019 walking accessibility (Africa only)")
    a = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    os.environ.setdefault("GDAL_CACHEMAX", str(config.GDAL_CACHE_MB))  # before GDAL's first read; workers inherit it
    data, ar = Data.from_env(), area(a.area)
    log.info("area %s, data %s, inputs %s", ar.name, data.root, {k: str(v) for k, v in config.inputs(data, ar).items()})
    issues = problems(data, ar)
    if a.walking:
        from .walking_pipeline import problems as walking_problems
        issues.extend(walking_problems(data, ar))
    if issues:
        for issue in issues:
            log.error(issue)
        sys.exit(2)
    if a.command == "check":
        log.info("all checks passed")
    else:
        pipeline.run(data, ar, include_walking=a.walking)
