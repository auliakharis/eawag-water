"""Preflight checks: missing or malformed inputs, missing tools, unwritable folders and full disks, in seconds."""

import importlib.util
import shutil
import tempfile

import pyarrow.parquet as pq

from .paths import REQUIRED, Paths
from .pipeline import COLUMNS

GB = 2**30
NEED_GB = 10  # density grids, tiles and their temporary inputs


def problems(paths: Paths) -> list[str]:
    inputs, out = paths.inputs, []
    for name in REQUIRED:
        if not inputs[name].is_file():
            out.append(f"{name}: {inputs[name]} is missing (set in {paths.file})")
    if inputs["water"].is_file() and (missing := sorted(set(COLUMNS) - set(pq.read_schema(inputs["water"]).names))):
        out.append(f"water: {inputs['water']} lacks columns {missing}")
    for module in ("openpyxl", "pycountry"):  # JMP workbook, ISO 3166 codes
        if importlib.util.find_spec(module) is None:
            out.append(f"python package {module} not installed (conda-forge: {module})")
    if shutil.which("tippecanoe") is None:
        out.append("tippecanoe not found (conda-forge: tippecanoe)")
    for folder in (paths.out, paths.cache):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=folder):
                pass
        except OSError as e:
            return [*out, f"{folder} is not writable: {e}"]
    if (free := shutil.disk_usage(paths.cache).free) < NEED_GB * GB:
        out.append(f"{paths.cache} has {free / GB:.1f} GB free, needs ~{NEED_GB} GB")
    return out
