"""Preflight checks: missing or malformed inputs, unwritable folders and full disks, in seconds."""

import shutil
import tempfile

import pyarrow.parquet as pq

from water_core.config import Area, Data
from water_core.schema import DrinkingWater

from . import config

GB = 2**30


def problems(data: Data, area: Area) -> list[str]:
    inputs = config.inputs(data, area)
    if not inputs:
        return [f"no derived/<source>/features/{{{area.name},world}}/drinking_water.parquet under {data.root}"]
    out = []
    for source, path in inputs.items():
        try:
            names = set(pq.read_schema(path).names)
        except Exception as e:
            out.append(f"{source}: {path} unreadable: {e}")
            continue
        if missing := [c.name for c in DrinkingWater.columns() if c.name not in names]:
            out.append(f"{source}: {path} lacks columns {missing}")
    folder = data.derived(config.SOURCE)
    need = sum(p.stat().st_size for p in inputs.values())  # the merged table is about the inputs' size
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder):
            pass
    except OSError as e:
        return [*out, f"{folder} is not writable: {e}"]
    if (free := shutil.disk_usage(folder).free) < need:
        out.append(f"{folder} has {free / GB:.1f} GB free, needs ~{need / GB:.1f} GB")
    return out
