"""python -m osm_pipeline [--area AREA] [--pbf PBF] [--backend B] [-v] COMMAND [CATEGORY ...]

check      verify inputs, tools, folders and free space (seconds; run before submitting a job)
prefilter  one pass over the source keeping everything the other commands need (run first on the planet)
regions    (re)build the admin regions of the area
extract    category GeoParquet (builds the regions if missing or stale)
discover   alias candidates for review (one pass over the full source)
schema     print the output schema
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from water_core.config import AREAS

from . import discover, pbf, pipeline, regions
from .categories import CATEGORIES
from .check import problems
from .config import BACKENDS, Context
from .rules import Category

log = logging.getLogger(__name__)


def _check(ctx: Context, categories: list[Category]) -> None:
    log.info("all checks passed")


def _prefilter(ctx: Context, categories: list[Category]) -> None:
    pbf.stage(ctx.pbf, regions.ADMIN + [s for c in categories for s in c.selectors()], ctx.cache)


def _regions(ctx: Context, categories: list[Category]) -> None:
    regions.build(ctx)


def _extract(ctx: Context, categories: list[Category]) -> None:
    for c in categories:
        pipeline.run(ctx, c)


def _discover(ctx: Context, categories: list[Category]) -> None:
    for c in categories:
        log.info("alias candidates -> %s", discover.discover(ctx, c))


COMMANDS = {"check": _check, "prefilter": _prefilter, "regions": _regions, "extract": _extract, "discover": _discover}


def main() -> None:
    p = argparse.ArgumentParser(prog="osm_pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=[*COMMANDS, "schema"])
    p.add_argument("categories", nargs="*", help=f"default: all ({', '.join(CATEGORIES)})")
    p.add_argument(
        "--area", default=os.environ.get("WATER_AREA", "dach"), choices=AREAS, help="default: $WATER_AREA or dach"
    )
    p.add_argument("--pbf", type=Path, help="OSM extract (default: $OSM_PBF or the area's extract)")
    p.add_argument("--backend", choices=BACKENDS, help="geometry backend (default: $OSM_BACKEND or pyosmium)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    if unknown := sorted(set(a.categories) - set(CATEGORIES)):
        p.error(f"unknown categories {unknown}; choose from {sorted(CATEGORIES)}")
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    categories = [CATEGORIES[c] for c in a.categories or CATEGORIES]

    if a.command == "schema":
        for c in categories:
            print(c.table.describe().to_string(index=False))
        return

    ctx = Context.from_env(a.area, a.pbf, a.backend)
    log.info("area %s, source %s, backend %s, data %s", ctx.area.name, ctx.pbf, ctx.backend, ctx.data.root)
    if issues := problems(ctx, a.command):
        for issue in issues:
            log.error(issue)
        sys.exit(2)
    COMMANDS[a.command](ctx, categories)
