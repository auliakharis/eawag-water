"""Access model on population cells (H3 res-9 centroids). Stage 1: each cell draws on its nearest eligible access point
p within radius(p); a point serves at most its capacity, shared among its cells in proportion to their population.
Stage 2: the cell's unserved rest draws the same way on its nearest enabled infrastructure facility. Also the distance
band of each stage's nearest point. Mirrored in ui/src/model.ts (browser recompute): keep both identical."""

import h3.api.basic_int as h3
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from water_core.dedup import EARTH_M

from .config import AP_CLASSES, AS_CLASS, ASSUMPTIONS, BANDS, TYPES, WORKERS


def capacity_class(points: pd.DataFrame) -> pd.Series:
    """Sphere class of each access point: a tap; a hand pump (human-powered abstraction, WHO A.11) or borehole; an
    open (dug) well; anything else or unclear: other."""
    ft, src = points.feature_type, points.jmp_source
    hand = points.who_abstraction.str.contains("A.11", regex=False, na=False) | (src == "borehole")
    dug = src.isin(["protected_well", "unprotected_well"])
    cls = np.select([ft == "water_tap", hand, dug], ["tap", "hand_pump", "open_well"], "other")
    return pd.Series(cls, index=points.index)


def type_code(records: pd.DataFrame) -> np.ndarray:
    """Model type of each kept record (index in TYPES): its capacity class (access points) or feature type."""
    name = np.where(records.layer == "access_point", capacity_class(records), records.feature_type)
    code = pd.Index(TYPES).get_indexer(name)
    if (code < 0).any():
        raise ValueError(f"records of unknown model type: {sorted(set(name[code < 0]))}")
    return code


def params(a: dict = ASSUMPTIONS):
    """Per type code: radius (m), capacity, enabled, infrastructure (stage 2)."""
    cls = [AS_CLASS.get(t, t) for t in TYPES]
    radius, cap, on = (np.array([a[c][k] for c in cls]) for k in range(3))
    return radius.astype(float), cap.astype(float), on.astype(bool), np.array([c not in AP_CLASSES for c in cls])


def capacity(code: np.ndarray) -> np.ndarray:
    """Default capacity of each record (NaN: type disabled)."""
    _, cap, on, _ = params()
    return np.where(on[code], cap[code], np.nan)


def centroids(cells: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    lat, lon = np.array([h3.cell_to_latlng(int(c)) for c in cells]).reshape(-1, 2).T
    return lon, lat


def xyz(lon, lat) -> np.ndarray:
    lo, la = np.radians(np.asarray(lon, float)), np.radians(np.asarray(lat, float))
    return EARTH_M * np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def chord(d_m: float) -> float:
    return 2 * EARTH_M * np.sin(d_m / (2 * EARTH_M))


def nearest(cells: np.ndarray, points: np.ndarray, code: np.ndarray, use: np.ndarray, radius: np.ndarray):
    """Per cell (xyz), the nearest usable point p (xyz) at great-circle distance <= radius[code[p]]: index, -1 if
    none. Ties go to the lower type code."""
    best, dist = np.full(len(cells), -1, np.int64), np.full(len(cells), np.inf)
    for c in np.unique(code[use]):
        idx = np.flatnonzero(use & (code == c))
        r = chord(radius[c])
        d, i = cKDTree(points[idx]).query(cells, distance_upper_bound=r * (1 + 1e-9), workers=WORKERS)
        hit = (d <= r) & (d < dist)
        best[hit], dist[hit] = idx[i[hit]], d[hit]
    return best


def band(cells: np.ndarray, points: np.ndarray, use: np.ndarray, bands=BANDS) -> np.ndarray:
    """Per cell, the distance band of its nearest usable point whatever the points' radius: the first i with
    distance <= bands[i], len(bands) if none."""
    edges = np.array([chord(b) for b in bands])
    if not use.any():
        return np.full(len(cells), len(bands), np.uint8)
    d, _ = cKDTree(points[use]).query(cells, distance_upper_bound=edges[-1] * (1 + 1e-9), workers=WORKERS)
    return np.searchsorted(edges, d).astype(np.uint8)


def served(pop: np.ndarray, point: np.ndarray, cap: np.ndarray) -> np.ndarray:
    """Population served of each cell: cells drawing on one point (index, -1: none) share min(capacity, their
    population) in proportion to their population."""
    has = point >= 0
    demand = np.bincount(point[has], weights=pop[has], minlength=len(cap))
    ratio = np.divide(np.minimum(cap, demand), demand, out=np.zeros(len(cap)), where=demand > 0)
    return np.where(has, pop * ratio[np.where(has, point, 0)], 0.0)


def model(cells: np.ndarray, pop: np.ndarray, points: np.ndarray, code: np.ndarray, ok: np.ndarray, a=ASSUMPTIONS):
    """Per cell: within_ap, served_ap (population), within_inf, served_inf (of the rest unserved by access points);
    band_ap, band_inf: distance band of the nearest eligible access point / enabled facility (`band`).
    cells, points: xyz; code: type code of each point; ok: eligible in the scenario."""
    radius, cap, on, inf = params(a)
    out, rest = {}, pop
    for stage, name in ((False, "ap"), (True, "inf")):
        use = ok & on[code] & (inf[code] == stage)
        out[f"band_{name}"] = band(cells, points, use)
        near = nearest(cells, points, code, use, radius)
        out[f"within_{name}"] = np.where(near >= 0, rest, 0.0)
        out[f"served_{name}"] = served(rest, near, cap[code])
        rest = rest - out[f"served_{name}"]
    return out
