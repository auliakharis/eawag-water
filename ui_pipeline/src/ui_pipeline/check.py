"""Preflight checks: missing or malformed inputs, missing tools, unwritable folders and full disks, in seconds."""

import importlib.util
import shutil
import tempfile

import pyarrow.parquet as pq

from water_core.config import Area, Data

from . import config
from .pipeline import COLUMNS

GB = 2**30
NEED_GB = 10  # density grids, tiles and their temporary inputs


def problems(data: Data, area: Area) -> list[str]:
    paths, out = config.inputs(data, area), []
    for name in ("water", "regions", "hrsl", "smod", "ghs_pop", "jmp"):
        if not paths[name].is_file():
            out.append(f"{name}: {paths[name]} is missing")
    if paths["water"].is_file() and (missing := sorted(set(COLUMNS) - set(pq.read_schema(paths["water"]).names))):
        out.append(f"water: {paths['water']} lacks columns {missing}")
    for module in ("openpyxl", "pycountry"):  # JMP workbook, ISO 3166 codes
        if importlib.util.find_spec(module) is None:
            out.append(f"python package {module} not installed (conda-forge: {module})")
    if shutil.which("tippecanoe") is None:
        out.append("tippecanoe not found (conda-forge: tippecanoe)")
    for folder in (config.out(data, area), config.cache(data, area)):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=folder):
                pass
        except OSError as e:
            return [*out, f"{folder} is not writable: {e}"]
    if (free := shutil.disk_usage(config.cache(data, area)).free) < NEED_GB * GB:
        out.append(f"{config.cache(data, area)} has {free / GB:.1f} GB free, needs ~{NEED_GB} GB")
    return out
