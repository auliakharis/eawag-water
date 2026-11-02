"""Duplicate detection: one real-world object recorded several times (as node and area, or in several datasets).

Strategies propose pairs of records in the same group; pairs form clusters, and each cluster keeps the
representative ranked first by `priority`. Records are flagged, never dropped. Works on lon/lat anywhere on the
globe: distances are geodesic, containment and overlap are computed in lon/lat.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components

AREAL = ("Polygon", "MultiPolygon")
EARTH_M = 6_371_008.8  # mean radius
M_PER_DEG = np.pi * EARTH_M / 180


def _present(g: gpd.GeoSeries) -> np.ndarray:
    return ~(g.isna() | g.is_empty).to_numpy()


def haversine_m(lon1, lat1, lon2, lat2) -> np.ndarray:
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_M * np.arcsin(np.sqrt(a))


@dataclass(frozen=True)
class Contained:
    """A point/line whose representative point lies inside an area of the same group."""

    name = "contained"

    def pairs(self, g: gpd.GeoSeries) -> np.ndarray:
        areal = g.geom_type.isin(AREAL).to_numpy()
        polys, others = np.flatnonzero(areal), np.flatnonzero(~areal & _present(g))
        i, j = shapely.STRtree(g.values[polys]).query(g.values[others].representative_point(), predicate="within")
        return np.column_stack([others[i], polys[j]])


@dataclass(frozen=True)
class Near:
    """Two non-area records of the same group within `max_m` metres (geodesic)."""

    max_m: float

    @property
    def name(self) -> str:
        return f"near_{self.max_m:g}m"

    def pairs(self, g: gpd.GeoSeries) -> np.ndarray:
        idx = np.flatnonzero(~g.geom_type.isin(AREAL).to_numpy() & _present(g))
        pts = g.values[idx].representative_point()
        x, y = shapely.get_x(pts), shapely.get_y(pts)
        # search radius in degrees: a degree of longitude shrinks with the latitude
        deg = 1.01 * self.max_m / (M_PER_DEG * np.cos(np.radians(np.minimum(np.abs(y) + 0.01, 89.9))))
        i, j = shapely.STRtree(pts).query(pts, predicate="dwithin", distance=deg)
        keep = (i < j) & (haversine_m(x[i], y[i], x[j], y[j]) <= self.max_m)
        return np.column_stack([idx[i[keep]], idx[j[keep]]])


@dataclass(frozen=True)
class Overlap:
    """Two areas of the same group whose intersection covers `min_share` of the smaller one."""

    min_share: float = 0.5

    @property
    def name(self) -> str:
        return f"overlap_{self.min_share:g}"

    def pairs(self, g: gpd.GeoSeries) -> np.ndarray:
        idx = np.flatnonzero(g.geom_type.isin(AREAL).to_numpy())
        polys = np.asarray(g.values[idx])
        i, j = shapely.STRtree(polys).query(polys, predicate="intersects")
        i, j = i[i < j], j[i < j]
        try:  # validating everything up front is slow on huge lakes
            inter = shapely.area(shapely.intersection(polys[i], polys[j]))
        except shapely.errors.GEOSException:  # repair only the geometries involved
            used = np.unique(np.r_[i, j])
            polys = polys.copy()
            polys[used] = shapely.make_valid(polys[used])
            inter = shapely.area(shapely.intersection(polys[i], polys[j]))
        keep = inter >= self.min_share * np.minimum(shapely.area(polys[i]), shapely.area(polys[j]))
        return np.column_stack([idx[i[keep]], idx[j[keep]]])


Strategy = Contained | Near | Overlap


def default_priority(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """Sort keys, best first: areas over points, larger areas, more stated fields (`raw`). Areas in square degrees
    rank correctly within a cluster."""
    n_fields = [len(json.loads(r)) for r in gdf["raw"]] if "raw" in gdf else 0
    area = np.nan_to_num(shapely.area(gdf.geometry.values))
    return pd.DataFrame({"areal": gdf.geom_type.isin(AREAL), "area": area, "n_fields": n_fields}, index=gdf.index)


def source_rank(sources: list[str]) -> Callable[[gpd.GeoDataFrame], pd.DataFrame]:
    """`default_priority` behind a source rank, best source first: for deduplicating across sources."""

    def priority(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
        rank = gdf["source"].map({s: len(sources) - i for i, s in enumerate(sources)}).fillna(0)
        return pd.concat([rank.rename("source_rank"), default_priority(gdf)], axis=1)

    return priority


def find(gdf: gpd.GeoDataFrame, strategies: list[Strategy], by: str = "feature_type", priority=default_priority):
    """DataFrame aligned to gdf: duplicate_of (the representative's feature_id) and dup_rule, on duplicates only."""
    n = len(gdf)
    out = pd.DataFrame({"duplicate_of": [None] * n, "dup_rule": None})
    if n and strategies:
        geoms = gdf.geometry.to_crs(4326).reset_index(drop=True)
        group = gdf[by].to_numpy()
        edges, rules = [], []
        for s in strategies:  # positional pairs (i, j) of records in the same group
            pairs = s.pairs(geoms)
            pairs = pairs[group[pairs[:, 0]] == group[pairs[:, 1]]]
            edges.append(pairs)
            rules += [s.name] * len(pairs)
        e = np.concatenate(edges)
        graph = coo_array((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
        _, label = connected_components(graph, directed=False)
        members = np.flatnonzero(np.bincount(label)[label] > 1)

        keys = priority(gdf.iloc[members]).set_axis(members)  # only members are ranked
        keys["_id"] = gdf["feature_id"].to_numpy()[members]  # ties: smallest id, independent of row order
        ranked = keys.sort_values(list(keys.columns), ascending=[False] * (keys.shape[1] - 1) + [True])
        best = ranked.index.to_series().groupby(label[ranked.index]).first()  # cluster -> representative
        rule = {**dict(zip(e[:, 1], rules, strict=True)), **dict(zip(e[:, 0], rules, strict=True))}

        rep_of = best.loc[label[members]].to_numpy()
        dups = members[members != rep_of]
        out.loc[dups, "duplicate_of"] = gdf["feature_id"].to_numpy()[rep_of[members != rep_of]]
        out.loc[dups, "dup_rule"] = [rule[i] for i in dups]
    return out.set_index(gdf.index)
