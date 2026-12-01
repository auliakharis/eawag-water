"""Gridded-population operations on WorldPop rasters (100 m, EPSG:4326).

The raster is processed in horizontal strips so memory stays bounded for large countries. Three
operations cover the needs of popserved:

  * block_sums        aggregate 100 m counts to coarser blocks (default 10x10 = ~1 km)
  * zone_counts       one pass that tabulates population by any combination of zone layers
                      (e.g. ADM1 x ADM2 x service area) and an urban/rural block mask
  * point_catchments  population within a radius of points (water points), with population of
                      overlapping catchments shared equally between the points (WPdx-style)

Requires the `spatial` extra (rasterio, shapely).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from rasterio.windows import Window
from rasterio.windows import transform as window_transform

EARTH_M_PER_DEG = 111_320.0


def read_geojson(path: Path, name_field: str = "shapeName") -> list[tuple[str, dict]]:
    """(name, geometry) pairs from a GeoJSON FeatureCollection (e.g. geoBoundaries)."""
    data = json.loads(Path(path).read_text())
    return [(f["properties"][name_field], f["geometry"]) for f in data["features"]]


def cell_area_km2(lat_deg: np.ndarray, res_deg: float) -> np.ndarray:
    """Area of a res x res degree cell centred at latitude `lat_deg`."""
    side = res_deg * EARTH_M_PER_DEG / 1000.0
    return side * side * np.cos(np.radians(lat_deg))


@dataclass
class PopulationGrid:
    path: Path
    strip_rows: int = 1000

    def __post_init__(self):
        self.path = Path(self.path)
        with rasterio.open(self.path) as src:
            self.width, self.height = src.width, src.height
            self.transform, self.crs, self.nodata = src.transform, src.crs, src.nodata
            self.res = src.res[0]

    def _strips(self, align: int = 1):
        step = max(align, (self.strip_rows // align) * align)
        with rasterio.open(self.path) as src:
            for r0 in range(0, self.height, step):
                h = min(step, self.height - r0)
                win = Window(0, r0, self.width, h)
                arr = src.read(1, window=win, masked=True).filled(0).astype(np.float64)
                np.clip(arr, 0, None, out=arr)
                yield r0, arr, window_transform(win, src.transform)

    def total(self) -> float:
        return float(sum(a.sum() for _, a, _ in self._strips()))

    def block_sums(self, factor: int = 10) -> tuple[np.ndarray, rasterio.Affine]:
        """Population summed over factor x factor blocks; returns (blocks, block transform)."""
        nby, nbx = -(-self.height // factor), -(-self.width // factor)
        out = np.zeros((nby, nbx))
        for r0, arr, _ in self._strips(align=factor):
            h, w = arr.shape
            pad = np.zeros((-(-h // factor) * factor, nbx * factor))
            pad[:h, :w] = arr
            b = pad.reshape(-1, factor, nbx, factor).sum(axis=(1, 3))
            out[r0 // factor: r0 // factor + b.shape[0]] = b
        t = self.transform
        return out, rasterio.Affine(t.a * factor, t.b, t.c, t.d, t.e * factor, t.f)

    def zone_counts(self, layers: dict[str, list[tuple[str, dict]]], urban_blocks: np.ndarray | None = None,
                    factor: int = 10, all_touched: bool = False, fill_edges: bool = False,
                    nearest_within_deg: float = 0.0) -> pd.DataFrame:
        """Population by every observed combination of zone ids (one column per layer) and urban flag.

        layers: {"adm1": [(name, geometry), ...], "service_area": [...]}; pixels outside every polygon
        of a layer get that layer's name None. Pixel-centre rasterisation (all_touched=False);
        fill_edges=True also gives pixels whose centre misses every polygon to a polygon they touch
        (coastlines and small islands on coarse grids). nearest_within_deg > 0 then gives populated pixels
        still outside every polygon to the nearest polygon within that distance (islands and coasts lost
        by simplified boundaries); people further away stay outside (gaps in the boundary data).
        """
        import shapely
        from shapely.geometry import shape

        names = {k: [n for n, _ in v] for k, v in layers.items()}
        sizes = {k: len(v) + 1 for k, v in layers.items()}  # code 0 = outside
        trees = {k: shapely.STRtree([g if hasattr(g, "bounds") else shape(g) for _, g in v])
                 for k, v in layers.items()} if nearest_within_deg > 0 else {}
        # latitude extent of every polygon, so each strip only rasterises the polygons it crosses
        ylims = {k: np.array([(g if hasattr(g, "bounds") else shape(g)).bounds[1::2] for _, g in v]).reshape(-1, 2)
                 for k, v in layers.items()}
        acc: dict[int, float] = {}
        for r0, arr, tr in self._strips(align=factor):
            key = np.zeros(arr.shape, dtype=np.int64)
            mult = 1
            top, bottom = tr.f, tr.f + tr.e * arr.shape[0]
            for k, feats in layers.items():
                hit = np.flatnonzero((ylims[k][:, 0] <= top) & (ylims[k][:, 1] >= bottom))
                shapes = [(feats[i][1], i + 1) for i in hit]
                if not shapes and nearest_within_deg <= 0:
                    mult *= sizes[k]
                    continue
                z = np.zeros(arr.shape, dtype="int32")
                if shapes:
                    z = features.rasterize(shapes, out_shape=arr.shape, transform=tr, fill=0,
                                           all_touched=all_touched, dtype="int32")
                if fill_edges and shapes:
                    edge = features.rasterize(shapes, out_shape=arr.shape, transform=tr, fill=0,
                                              all_touched=True, dtype="int32")
                    z = np.where(z == 0, edge, z)
                if nearest_within_deg > 0:
                    rr, cc = np.nonzero((z == 0) & (arr > 0))
                    if rr.size:
                        x, y = tr * (cc + 0.5, rr + 0.5)
                        i, j = trees[k].query_nearest(shapely.points(x, y), max_distance=nearest_within_deg)
                        z[rr[i], cc[i]] = j + 1
                key += z.astype(np.int64) * mult
                mult *= sizes[k]
            if urban_blocks is not None:
                rows = (np.arange(arr.shape[0]) + r0) // factor
                cols = np.arange(arr.shape[1]) // factor
                u = urban_blocks[rows][:, cols].astype(np.int64)
                key += u * mult
            m = arr > 0
            uniq, inv = np.unique(key[m], return_inverse=True)
            sums = np.bincount(inv, weights=arr[m])
            for kk, ss in zip(uniq.tolist(), sums.tolist()):
                acc[kk] = acc.get(kk, 0.0) + ss
        rows = []
        for kk, pop in acc.items():
            rec, rem = {}, kk
            for k in layers:
                code = rem % sizes[k]
                rem //= sizes[k]
                rec[k] = names[k][code - 1] if code else None
            if urban_blocks is not None:
                rec["urban"] = bool(rem % 2)
            rec["pop"] = pop
            rows.append(rec)
        return pd.DataFrame(rows)

    def point_catchments(self, lon: np.ndarray, lat: np.ndarray, radius_m: float = 1000.0,
                         active: np.ndarray | None = None) -> pd.DataFrame:
        """Population within `radius_m` of each point.

        local_pop   : all people within the radius
        shared_pop  : people within the radius divided by the number of *active* points whose radius
                      also covers them (people near several functional water points are split between
                      them; WPdx-style crowding adjustment)
        n_neighbours: active points within 2 x radius (redundancy indicator)
        """
        lon, lat = np.asarray(lon, float), np.asarray(lat, float)
        active = np.ones(lon.size, bool) if active is None else np.asarray(active, bool)
        t = self.transform  # north-up grid: no rotation terms
        col_f, row_f = (lon - t.c) / t.a, (lat - t.f) / t.e
        rows, cols = np.floor(row_f).astype(int), np.floor(col_f).astype(int)
        ry = int(np.ceil(radius_m / (self.res * EARTH_M_PER_DEG)))
        local = np.zeros(lon.size)
        shared = np.zeros(lon.size)
        pad = ry + 1
        for r0, arr, _ in self._strips():
            h = arr.shape[0]
            sel = np.where((rows >= r0 - pad) & (rows < r0 + h + pad))[0]
            if sel.size == 0:
                continue
            count = np.zeros_like(arr)
            disks = []
            for i in sel:
                rx = int(np.ceil(radius_m / (self.res * EARTH_M_PER_DEG * max(np.cos(np.radians(lat[i])), 1e-6))))
                y0, y1 = max(rows[i] - ry, r0), min(rows[i] + ry + 1, r0 + h)
                x0, x1 = max(cols[i] - rx, 0), min(cols[i] + rx + 1, self.width)
                if y0 >= y1 or x0 >= x1:
                    disks.append(None)
                    continue
                yy, xx = np.mgrid[y0:y1, x0:x1]
                dy = (yy - row_f[i] + 0.5) * self.res * EARTH_M_PER_DEG
                dx = (xx - col_f[i] + 0.5) * self.res * EARTH_M_PER_DEG * np.cos(np.radians(lat[i]))
                inside = dx * dx + dy * dy <= radius_m * radius_m
                disks.append((y0 - r0, y1 - r0, x0, x1, inside))
                if active[i]:
                    count[y0 - r0:y1 - r0, x0:x1] += inside
            for i, d in zip(sel, disks):
                if d is None:
                    continue
                a0, a1, x0, x1, inside = d
                block = arr[a0:a1, x0:x1]
                local[i] += block[inside].sum()
                c = count[a0:a1, x0:x1][inside]
                share = np.where(c > 0, 1.0 / np.maximum(c, 1), 1.0) if active[i] else np.zeros_like(c)
                shared[i] += (block[inside] * share).sum()
        # redundancy: active neighbours within 2 x radius (planar approximation, fine at this scale)
        x = lon * np.cos(np.radians(lat)) * EARTH_M_PER_DEG
        y = lat * EARTH_M_PER_DEG
        order = np.argsort(y)
        ys = y[order]
        n_nb = np.zeros(lon.size, int)
        for j, i in enumerate(order):
            lo, hi = np.searchsorted(ys, [y[i] - 2 * radius_m, y[i] + 2 * radius_m])
            cand = order[lo:hi]
            d2 = (x[cand] - x[i]) ** 2 + (y[cand] - y[i]) ** 2
            n_nb[i] = int(((d2 <= (2 * radius_m) ** 2) & active[cand]).sum() - (1 if active[i] else 0))
        return pd.DataFrame({"local_pop": local, "shared_pop": shared, "n_neighbours": n_nb})


def classify_urban_blocks(blocks: np.ndarray, block_transform, urban_share: float) -> tuple[np.ndarray, float]:
    """Mark the densest blocks as urban until they hold `urban_share` (0-1) of the population.

    Calibrates the grid to the national urban definition used by the JMP (UN WUP urban share), since
    national urban/rural boundaries are rarely available as polygons. Returns (mask, density threshold).
    """
    lat = block_transform.f + block_transform.e * (np.arange(blocks.shape[0]) + 0.5)
    area = cell_area_km2(lat, abs(block_transform.e))[:, None] * np.ones((1, blocks.shape[1]))
    dens = np.where(area > 0, blocks / area, 0)
    flat_d, flat_p = dens.ravel(), blocks.ravel()
    order = np.argsort(-flat_d)
    cum = np.cumsum(flat_p[order])
    target = urban_share * cum[-1]
    n = int(np.searchsorted(cum, target)) + 1 if urban_share > 0 else 0
    mask = np.zeros(flat_d.size, bool)
    mask[order[:n]] = True
    threshold = float(flat_d[order[n - 1]]) if n else float("inf")
    return mask.reshape(blocks.shape), threshold
