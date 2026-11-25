"""HRSL pixel-centre accounting for walking, using the existing region and H3 conventions."""

import logging
import multiprocessing as mp
import time
from pathlib import Path

import h3.api.basic_int as h3
import numpy as np
import pandas as pd
import rasterio
import shapely
from rasterio.features import rasterize
from rasterio.windows import Window

from water_core.utils import atomic

from . import aggregate, config, population, walking

log = logging.getLogger(__name__)
_state = {}


def pixel_table(lon, lat, region, pop, status, res=None) -> pd.DataFrame:
    """Use res-9 -> res-6 ancestry, exactly as aggregate.table, not direct res-6 lookup.
    Uncovered = total - covered, including unclassified; unknown is retained separately
    so a masked location is never silently described as a modelled long walk.
    """
    cell = np.fromiter(map(h3.latlng_to_cell, lat, lon, [config.POP_RES] * len(lat)), np.uint64, len(lat))
    covered = pop * (status == 1)
    df = pd.DataFrame(
        {
            "cell": aggregate.parent(cell, max(config.HEX) if res is None else res),
            "region": region,
            "pop_walk_total": pop,
            "pop_walk_covered": covered,
            "pop_walk_uncovered": pop - covered,
            "pop_walk_unknown": pop * (status == walking.UNKNOWN),
        }
    )
    return df.groupby(["cell", "region"], sort=False)[walking.FIELDS].sum()


def sample(src, lon, lat) -> np.ndarray:
    """Sample native coverage cells by HRSL pixel centres; read only their bounding window."""
    t = src.transform
    col = np.floor((lon - t.c) / t.a).astype(int)
    row = np.floor((lat - t.f) / t.e).astype(int)
    out = np.full(len(lon), walking.UNKNOWN, np.uint8)
    ok = (col >= 0) & (col < src.width) & (row >= 0) & (row < src.height)
    if ok.any():
        c, r = col[ok].min(), row[ok].min()
        win = Window(c, r, col[ok].max() - c + 1, row[ok].max() - r + 1)
        a = src.read(1, window=win)
        out[ok] = a[row[ok] - r, col[ok] - c]
    return out


def _window(job):
    c, r = job
    s = _state
    dest = s["cache"] / f"{c}_{r}.parquet"
    if dest.is_file():
        return dest
    if "src" not in s:
        s["src"] = rasterio.open(s["hrsl"])
        s["coverage"] = rasterio.open(s["coverage_path"])
    win = Window(c, r, config.WINDOW, config.WINDOW).intersection(Window(0, 0, s["src"].width, s["src"].height))
    t, box = s["src"].window_transform(win), s["src"].window_bounds(win)
    hits = s["tree"].query(shapely.box(*box), predicate="intersects")
    empty = pd.DataFrame(columns=["cell", "region", *walking.FIELDS]).set_index(["cell", "region"])
    result = empty
    if len(hits):
        pop = s["src"].read(1, window=win, masked=True, out_dtype="float32").filled(0)
        pop[~np.isfinite(pop) | (pop < 0)] = 0
        if pop.any():
            shapes = ((shapely.clip_by_rect(s["shapes"][i], *box), i + 1) for i in hits)
            reg = rasterize(shapes, out_shape=pop.shape, transform=t, fill=0, dtype="int16")
            rr, cc = np.nonzero((pop > 0) & (reg > 0))
            lon, lat = t.c + (cc + 0.5) * t.a, t.f + (rr + 0.5) * t.e
            weights = pop[rr, cc].astype(float)
            status = sample(s["coverage"], lon, lat)
            result = pixel_table(lon, lat, reg[rr, cc] - 1, weights, status, s["res"])
            # Independent direct raster sums versus H3/region bins for every window.
            direct = [
                weights.sum(),
                weights[status == 1].sum(),
                weights[status != 1].sum(),
                weights[status == walking.UNKNOWN].sum(),
            ]
            np.testing.assert_allclose(result.sum().to_numpy(float), direct, rtol=1e-10, atol=1e-5)
    with atomic(dest) as tmp:
        result.to_parquet(tmp)
    return dest


def run(hrsl, regions, coverage, cache: Path, workers: int, res=None) -> pd.DataFrame:
    cache.mkdir(parents=True, exist_ok=True)
    shapes = regions.geometry.to_numpy()
    with rasterio.open(hrsl) as src:
        if src.crs != rasterio.crs.CRS.from_epsg(4326) or src.transform.b or src.transform.d:
            raise ValueError("HRSL must use the existing north-up WGS84 pixel grid")
        c, r, w, h = population.extent(src.transform, regions.total_bounds)
    jobs = [(x, y) for y in range(r, r + h, config.WINDOW) for x in range(c, c + w, config.WINDOW)]
    _state.update(
        res=max(config.HEX) if res is None else res,
        hrsl=hrsl,
        coverage_path=coverage,
        shapes=shapes,
        tree=shapely.STRtree(shapes),
        cache=cache,
    )
    parts = []
    last_log = time.monotonic()
    try:
        with mp.get_context("fork").Pool(workers, maxtasksperchild=100) as pool:
            for i, path in enumerate(pool.imap(_window, jobs, chunksize=1), 1):
                part = pd.read_parquet(path)
                if len(part):
                    parts.append(part)
                if i % 100 == 0 or i == len(jobs) or time.monotonic() - last_log >= 30:
                    log.info("walking HRSL: %d / %d windows (cached windows reused)", i, len(jobs))
                    last_log = time.monotonic()
                if len(parts) >= 100:
                    parts = [pd.concat(parts).groupby(level=[0, 1]).sum()]
    finally:
        _state.clear()
    if not parts:
        raise ValueError("no HRSL population in the selected area")
    return pd.concat(parts).groupby(level=[0, 1]).sum()
