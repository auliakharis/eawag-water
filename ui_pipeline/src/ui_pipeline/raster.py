"""Population layer: the density grids drawn as 256 px web-mercator PNG tiles (log colour ramp, transparent where
empty) into one PMTiles file. A tile's children are drawn only if it has people."""

import io
import math
import multiprocessing as mp
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.windows import from_bounds

from .config import POP_ZOOMS, WORKERS
from .pmtiles import Writer, tile_id

RAMP = [(1, "#f2f0f7"), (10, "#dadaeb"), (100, "#bcbddc"), (1000, "#9e9ac8"), (5000, "#756bb1"), (20000, "#54278f")]
ALPHA = (0.35, 0.9)  # at the ramp's ends
_grids: dict = {}


def palette() -> tuple[bytes, bytes]:
    """RGB palette and alpha of the 256 colour indices: 0 transparent, 1..255 the log ramp."""
    logs = np.log10([d for d, _ in RAMP])
    rgb = np.array([[int(c[i : i + 2], 16) for i in (1, 3, 5)] for _, c in RAMP], float)
    t = np.linspace(logs[0], logs[-1], 255)
    cols = np.column_stack([np.interp(t, logs, rgb[:, k]) for k in range(3)])
    alpha = np.interp(t, logs[[0, -1]], ALPHA) * 255
    return bytes([0, 0, 0, *np.round(cols).astype(np.uint8).ravel()]), bytes([0, *np.round(alpha).astype(np.uint8)])


PALETTE, ALPHAS = palette()


def bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    n = 1 << z
    lat = [math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v / n)))) for v in (y + 1, y)]
    return x / n * 360 - 180, lat[0], (x + 1) / n * 360 - 180, lat[1]


def grid_of(z: int) -> str:
    return next(name for name, (lo, hi) in POP_ZOOMS.items() if lo <= z <= hi)


def tile(job: tuple[int, int, int]) -> bytes | None:
    """PNG of the tile, None if nobody lives there."""
    z, x, y = job
    name = grid_of(z)
    if name not in _grids:
        _grids[name] = rasterio.open(_grids["paths"][name])
    src = _grids[name]
    w, s, e, n = bounds(z, x, y)
    lat_rows = 1024
    a = src.read(1, window=from_bounds(w, s, e, n, src.transform), out_shape=(lat_rows, 256), boundless=True,
                 fill_value=0, resampling=Resampling.average)  # fmt: skip
    if not (a >= RAMP[0][0]).any():
        return None
    merc_y = (y + (np.arange(256) + 0.5) / 256) / (1 << z)
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * merc_y))))
    a = a[np.clip(((n - lat) / (n - s) * lat_rows).astype(int), 0, lat_rows - 1)]
    lo, hi = math.log10(RAMP[0][0]), math.log10(RAMP[-1][0])
    idx = np.where(a >= RAMP[0][0], 1 + np.clip((np.log10(np.maximum(a, 1e-9)) - lo) / (hi - lo) * 254, 0, 254), 0)
    img = Image.fromarray(idx.astype(np.uint8), "P")
    img.putpalette(PALETTE)
    buf = io.BytesIO()
    img.save(buf, "PNG", transparency=ALPHAS, optimize=True)
    return buf.getvalue()


def children(tiles: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    return [(z + 1, 2 * x + dx, 2 * y + dy) for z, x, y in tiles for dx in (0, 1) for dy in (0, 1)]


def write(grids: dict[str, Path], area_bounds, path: Path) -> int:
    """population.pmtiles from the density grids (people per km2); returns the number of tiles."""
    lo, hi = min(z for z, _ in POP_ZOOMS.values()), max(z for _, z in POP_ZOOMS.values())
    n = 1 << lo
    w, s, e, nb = area_bounds
    xs = range(int((w + 180) / 360 * n), int((e + 180) / 360 * n) + 1)
    ys = [int((1 - math.asinh(math.tan(math.radians(v))) / math.pi) / 2 * n) for v in (nb, s)]
    jobs, out = [(lo, x, y) for x in xs for y in range(ys[0], ys[1] + 1)], Writer(path)
    _grids["paths"] = {k: str(v) for k, v in grids.items()}
    try:
        with mp.get_context("fork").Pool(WORKERS, maxtasksperchild=2000) as pool:
            for _ in range(lo, hi + 1):
                jobs.sort(key=lambda j: tile_id(*j))
                done = []
                for job, png in zip(jobs, pool.imap(tile, jobs, chunksize=16), strict=True):
                    if png:
                        out.add(*job, png)
                        done.append(job)
                jobs = children(done)
    finally:
        _grids.clear()
    ramp = [[d, c] for d, c in RAMP]
    out.close(area_bounds, lo, hi, {"name": "population", "attribution": "HRSL © Meta, CIESIN", "ramp": ramp,
                                    "units": "people per km2"})  # fmt: skip
    return len(out.entries)
