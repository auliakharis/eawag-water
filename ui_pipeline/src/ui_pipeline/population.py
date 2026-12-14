"""One pass over HRSL in 1-degree windows (parallel): the populated 30 m pixels inside the area's regions summed per
(H3 res-9 cell, region), the population cells of the access model; writes the density grids of the population layer."""

import logging
import multiprocessing as mp
from pathlib import Path

import geopandas as gpd
import h3.api.basic_int as h3
import numpy as np
import pandas as pd
import rasterio
import shapely
from affine import Affine
from rasterio.features import rasterize
from rasterio.windows import Window

from water_core.dedup import M_PER_DEG

from .config import GRID, POP_RES, WINDOW, WORKERS

log = logging.getLogger(__name__)
_state: dict = {}  # set before the workers fork: hrsl path, region shapes and tree


def km2_per_pixel(lat: np.ndarray, deg: float) -> np.ndarray:
    return (M_PER_DEG * deg) ** 2 * np.cos(np.radians(lat)) / 1e6


def extent(transform: Affine, bounds) -> tuple[int, int, int, int]:
    """Column, row, width, height in pixels of the windows covering bounds (aligned to WINDOW)."""
    (x0, y0), (x1, y1) = ~transform * (bounds[0], bounds[3]), ~transform * (bounds[2], bounds[1])
    c0, r0 = int(x0 // WINDOW * WINDOW), int(y0 // WINDOW * WINDOW)
    return c0, r0, int(-(-x1 // WINDOW) * WINDOW) - c0, int(-(-y1 // WINDOW) * WINDOW) - r0


def _window(job: tuple[int, int]):
    c, r = job
    s = _state
    if "src" not in s:
        s["src"] = rasterio.open(s["hrsl"])
    win = Window(c, r, WINDOW, WINDOW)
    t = rasterio.windows.transform(win, s["src"].transform)
    box = rasterio.windows.bounds(win, s["src"].transform)
    hits = s["tree"].query(shapely.box(*box), predicate="intersects")
    if not len(hits):
        return None
    edge = c < 0 or r < 0 or c + WINDOW > s["src"].width or r + WINDOW > s["src"].height  # world: past the raster
    pop = np.nan_to_num(s["src"].read(1, window=win, out_dtype="float32", boundless=edge, fill_value=0))
    if not pop.any():
        return None
    shapes = ((shapely.clip_by_rect(s["shapes"][i], *box), i + 1) for i in hits)
    region = rasterize(shapes, out_shape=pop.shape, transform=t, fill=0, dtype="int16")
    pop[region == 0] = 0
    rows, cols = np.nonzero(pop)
    lon, lat = t.c + (cols + 0.5) * t.a, t.f + (rows + 0.5) * t.e
    cell = np.fromiter(map(h3.latlng_to_cell, lat.tolist(), lon.tolist(), [POP_RES] * len(lat)), np.uint64, len(lat))
    df = pd.DataFrame({"cell": cell, "region": region[rows, cols] - 1, "pop": pop[rows, cols].astype(float)})
    grids = {}
    for name, g in GRID.items():
        n = WINDOW // g
        lat_g = t.f + (np.arange(n) + 0.5) * g * t.e
        grids[name] = (pop.reshape(n, g, n, g).sum((1, 3)) / km2_per_pixel(lat_g, g * t.a)[:, None]).astype("float32")
    return c, r, df.groupby(list(df.columns[:-1]), sort=False).pop.sum().reset_index(), grids


def second(path: Path, regions: gpd.GeoDataFrame, res: int, rows: int = 600) -> pd.DataFrame:
    """A second population estimate (GHS-POP 2025, 30 arcsec, WGS84) summed per (H3 cell at res, region): pixels
    assigned by their centre (~40 pixels per res-6 cell), inside the regions as rasterised at pixel centres.
    Columns cell, region, pop."""
    shapes = regions.geometry.to_numpy()
    tree, parts = shapely.STRtree(shapes), []
    with rasterio.open(path) as src:
        bounds = rasterio.windows.from_bounds(*regions.total_bounds, src.transform).round_offsets().round_lengths()
        for r in range(int(bounds.row_off), int(bounds.row_off + bounds.height), rows):
            win = Window(bounds.col_off, r, bounds.width, rows).intersection(Window(0, 0, src.width, src.height))
            t, box = src.window_transform(win), rasterio.windows.bounds(win, src.transform)
            pop = src.read(1, window=win).astype("float32")
            pop[~(pop > 0)] = 0
            hits = tree.query(shapely.box(*box), predicate="intersects")
            if not len(hits) or not pop.any():
                continue
            region = rasterize(((shapely.clip_by_rect(shapes[i], *box), i + 1) for i in hits), out_shape=pop.shape,
                               transform=t, fill=0, dtype="int16")  # fmt: skip
            rr, cc = np.nonzero((pop > 0) & (region > 0))
            lon, lat = t.c + (cc + 0.5) * t.a, t.f + (rr + 0.5) * t.e
            cell = np.fromiter(
                map(h3.latlng_to_cell, lat.tolist(), lon.tolist(), [res] * len(lat)), np.uint64, len(lat)
            )
            parts.append(pd.DataFrame({"cell": cell, "region": region[rr, cc] - 1, "pop": pop[rr, cc].astype(float)}))
    return pd.concat(parts, ignore_index=True).groupby(["cell", "region"]).pop.sum().reset_index()


def run(hrsl: Path, regions: gpd.GeoDataFrame, cache: Path) -> pd.DataFrame:
    """Population cells: cell (H3 res 9), region (row of `regions`), pop (float32), sorted by cell and region.
    Writes cache/density_<grid>.tif (people per km2)."""
    shapes = regions.geometry.to_numpy()
    with rasterio.open(hrsl) as src:
        transform = src.transform
    c0, r0, width, height = extent(transform, regions.total_bounds)
    jobs = [(c, r) for r in range(r0, r0 + height, WINDOW) for c in range(c0, c0 + width, WINDOW)]
    _state.update(hrsl=str(hrsl), shapes=shapes, tree=shapely.STRtree(shapes))
    cache.mkdir(parents=True, exist_ok=True)
    # the fine grid is written per window (aligned 400 px tiles), the coarse one (~0.5 GB for africa) kept in memory
    fine, coarse = (min(GRID, key=GRID.get), max(GRID, key=GRID.get))
    profile = dict(driver="GTiff", count=1, dtype="float32", crs="EPSG:4326", tiled=True, blockxsize=400,
                   blockysize=400, compress="deflate", predictor=3, sparse_ok=True, bigtiff="yes")  # fmt: skip
    g = GRID[fine]
    out = rasterio.open(cache / f"density_{fine}.tif", "w", width=width // g, height=height // g,
                        transform=transform * Affine.translation(c0, r0) * Affine.scale(g), **profile)  # fmt: skip
    gc = GRID[coarse]
    grid = np.zeros((height // gc, width // gc), np.float32)
    parts, done = [], 0
    try:
        with mp.get_context("fork").Pool(WORKERS, maxtasksperchild=200) as pool:
            for res in pool.imap_unordered(_window, jobs, chunksize=2):
                done += 1
                if done % 500 == 0:
                    log.info("%d / %d windows", done, len(jobs))
                if res is None:
                    continue
                c, r, df, grids = res
                parts.append(df)
                n = WINDOW // g
                out.write(grids[fine], 1, window=Window((c - c0) // g, (r - r0) // g, n, n))
                y, x, m = (r - r0) // gc, (c - c0) // gc, WINDOW // gc
                grid[y : y + m, x : x + m] = grids[coarse]
    finally:
        out.close()
        _state.clear()
    with rasterio.open(cache / f"density_{coarse}.tif", "w", width=grid.shape[1], height=grid.shape[0],
                       transform=transform * Affine.translation(c0, r0) * Affine.scale(gc), **profile) as dst:  # fmt: skip
        dst.write(grid, 1)
    del grid
    units = pd.concat(parts, ignore_index=True).groupby(["cell", "region"]).pop.sum().reset_index()
    return units.astype({"region": "int16", "pop": "float32"})
