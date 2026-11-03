"""python -m merge_pipeline [--area AREA] [-v] COMMAND

check  find every source's dataset, verify its columns, writable folders and free space (seconds)
run    merged table, candidate pairs and report of the area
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
    p = argparse.ArgumentParser(
        prog="merge_pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    p.add_argument("command", choices=["check", "run"])
    p.add_argument(
        "--area", default=os.environ.get("WATER_AREA", "dach"), choices=AREAS, help="default: $WATER_AREA or dach"
    )
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    data, ar = Data.from_env(), area(a.area)
    log.info("area %s, data %s, inputs %s", ar.name, data.root, {s: str(p) for s, p in config.inputs(data, ar).items()})
    if issues := problems(data, ar):
        for issue in issues:
            log.error(issue)
        sys.exit(2)
    if a.command == "check":
        log.info("all checks passed")
    else:
        pipeline.run(data, ar)
