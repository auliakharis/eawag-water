"""Preflight checks: find missing inputs, unwritable folders and full disks in seconds, before a job starts."""

import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import pbf
from .config import Context

GB = 2**30
SHAPEFILE_PARTS = (".shp", ".shx", ".dbf", ".prj")


def _source(ctx: Context) -> str | None:
    src = ctx.pbf
    if not (src.is_file() and os.access(src, os.R_OK) and src.stat().st_size > 0):
        return f"source {src} is missing, empty or unreadable (set OSM_PBF or --pbf)"
    if not src.name.endswith(".pbf"):
        return f"source {src} is not an .osm.pbf file"


def _osmium(ctx: Context) -> str | None:
    exe = pbf.executable()
    if exe is None or subprocess.run([exe, "--version"], capture_output=True).returncode != 0:
        return "osmium-tool not found or not working (conda-forge: osmium-tool)"


def _writable(folder: Path, need_bytes: int) -> str | None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder):
            pass
    except OSError as e:
        return f"{folder} is not writable: {e}"
    if (free := shutil.disk_usage(folder).free) < need_bytes:
        return f"{folder} has {free / GB:.1f} GB free, needs ~{need_bytes / GB:.1f} GB"


def _data(ctx: Context) -> str | None:
    """Filtered extracts, conversions and features take ~2% of the source."""
    size = ctx.pbf.stat().st_size if ctx.pbf.is_file() else 0
    return _writable(ctx.cache, max(GB, size // 50))


def _land(ctx: Context) -> str | None:
    if missing := [s for s in SHAPEFILE_PARTS if not ctx.land.with_suffix(s).is_file()]:
        return f"land polygons {ctx.land} missing ({', '.join(missing)}): see README"


def _backend(ctx: Context) -> str | None:
    if ctx.backend != "quackosm":
        return None
    if importlib.util.find_spec("quackosm") is None:
        return "backend quackosm is not installed (conda-forge: quackosm)"
    return _writable(ctx.tmp, 2 * GB)  # DuckDB spills here


ALL = (_source, _osmium, _data, _land, _backend)
NEEDS = {
    "prefilter": (_source, _osmium, _data),
    "discover": (_source, _osmium, _data),
    "regions": ALL,
    "extract": ALL,
    "check": ALL,
}


def problems(ctx: Context, command: str) -> list[str]:
    results = (check(ctx) for check in NEEDS.get(command, ()))
    return [r for r in results if r]
