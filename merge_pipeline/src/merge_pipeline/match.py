"""Cross-source duplicates. Each source delivers its dataset deduplicated within itself; here kept records of
different sources whose feature types share a `MATCH_GROUP` form stars. Sources are taken in rank order: every record
of the best-ranked source is a representative; each record of a later source joins the nearest representative of an
earlier source within `near_m` (geodesic; always the distance to the representative, so no chaining through members),
else becomes a representative itself. A record joining a cluster that already holds a record of its source (an extra)
must `agree` with that source's nearest member. Records are flagged, never dropped; within-source duplicates of a
record that becomes a duplicate are re-pointed to its representative.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from water_core.dedup import EARTH_M
from water_core.drinking_water import MATCH_GROUP
from water_core.schema import DrinkingWater

from .schema import Candidate

CROSS = "cross_source"  # dup_rule prefix


def xyz(lon, lat) -> np.ndarray:
    lo, la = np.radians(np.asarray(lon, float)), np.radians(np.asarray(lat, float))
    return EARTH_M * np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def pairs(lon, lat, max_m: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(i, j, metres) of all point pairs i < j within max_m, great-circle distance."""
    tree = cKDTree(xyz(lon, lat))
    ij = tree.query_pairs(2 * EARTH_M * np.sin(max_m / (2 * EARTH_M)), output_type="ndarray")
    i, j = ij[:, 0], ij[:, 1]
    chord = np.linalg.norm(tree.data[i] - tree.data[j], axis=1)
    d = 2 * EARTH_M * np.arcsin(np.minimum(chord / (2 * EARTH_M), 1))
    keep = d <= max_m
    return i[keep], j[keep], d[keep]


def rank(gdf: gpd.GeoDataFrame, sources: list[str]) -> np.ndarray:
    """Per row, its source's position: listed sources first, then the others alphabetically."""
    order = [*sources, *sorted(set(gdf.source) - set(sources))]
    return gdf.source.map({s: k for k, s in enumerate(order)}).to_numpy()


def cross_pairs(gdf: gpd.GeoDataFrame, max_m: float, sources: list[str]) -> pd.DataFrame:
    """Kept records of different sources in one match group within max_m: row positions a (the better-ranked source),
    b and distance_m."""
    pos = np.flatnonzero(gdf.kept.to_numpy() & np.isfinite(gdf.lon.to_numpy()) & np.isfinite(gdf.lat.to_numpy()))
    i, j, d = pairs(gdf.lon.to_numpy()[pos], gdf.lat.to_numpy()[pos], max_m)
    a, b = pos[i], pos[j]
    src, grp, r = gdf.source.to_numpy(), gdf.feature_type.map(MATCH_GROUP).to_numpy(), rank(gdf, sources)
    ok = (src[a] != src[b]) & (grp[a] == grp[b])
    a, b, d = a[ok], b[ok], d[ok]
    swap = r[a] > r[b]
    return pd.DataFrame({"a": np.where(swap, b, a), "b": np.where(swap, a, b), "distance_m": d})


def agree(gdf: gpd.GeoDataFrame, first: np.ndarray, extra: np.ndarray) -> np.ndarray:
    """Whether an extra record of a source may join its cluster: the feature type of the source's first (nearest)
    member, and another report: two records of one source observed on the same day (fully stated) are taken as two
    points of one survey, so as two objects."""
    ft, obs = gdf.feature_type.to_numpy(), gdf.observed.fillna("").to_numpy(str)
    same_day = (obs[first] == obs[extra]) & (np.char.str_len(obs[first]) == 10)
    return (ft[first] == ft[extra]) & ~same_day


def star(
    gdf: gpd.GeoDataFrame, pairs: pd.DataFrame, near_m: float, sources: list[str]
) -> tuple[np.ndarray, np.ndarray]:
    """Row of each row's representative (its own if none), from `pairs` (a: the better-ranked source) within near_m,
    and whether a row joined as an extra (a further record of a source already in its cluster)."""
    p = pairs[pairs.distance_m <= near_m]
    a, b, d = p.a.to_numpy(), p.b.to_numpy(), p.distance_m.to_numpy()
    r, ids = rank(gdf, sources), gdf.feature_id.to_numpy()
    hub, extra = np.arange(len(gdf)), np.zeros(len(gdf), bool)
    for k in np.unique(r[b]):  # later sources in turn; the representatives of earlier ones are final
        s = np.flatnonzero((r[b] == k) & (hub[a] == a))
        s = s[np.lexsort((ids[a[s]], d[s], b[s]))]
        s = s[np.diff(b[s], prepend=-1) != 0]  # each record's nearest representative
        s = s[np.lexsort((ids[b[s]], d[s], a[s]))]
        first = np.diff(a[s], prepend=-1) != 0  # the cluster's nearest record of this source
        primary = b[s][np.maximum.accumulate(np.where(first, np.arange(len(s)), 0))]
        ok = first | agree(gdf, primary, b[s])
        hub[b[s][ok]] = a[s][ok]
        extra[b[s][ok & ~first]] = True
    return hub, extra


def link(gdf: gpd.GeoDataFrame, pairs: pd.DataFrame, near_m: float, sources: list[str]) -> pd.DataFrame:
    """duplicate_of, dup_rule, kept aligned to gdf, adding the cross-source duplicates among `pairs` within near_m."""
    hub, extra = star(gdf, pairs, near_m, sources)
    dup = np.flatnonzero(hub != np.arange(len(gdf)))
    ids = gdf.feature_id.to_numpy()
    new = pd.Series(ids[hub[dup]], index=ids[dup])
    out = gdf[["duplicate_of", "dup_rule"]].copy()
    out.loc[out.index[dup], "duplicate_of"] = new.to_numpy()
    out.loc[out.index[dup], "dup_rule"] = np.where(
        extra[dup], f"{CROSS}_near_{near_m:g}m_extra", f"{CROSS}_near_{near_m:g}m"
    )
    out["duplicate_of"] = out.duplicate_of.map(new).fillna(out.duplicate_of)  # follow a record that joined
    out["kept"] = gdf.included & out.duplicate_of.isna()
    return out


def candidates(gdf: gpd.GeoDataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """`pairs` of records still kept: within near_m the extras `agree` refused, beyond it the pairs to review."""
    kept = gdf.kept.to_numpy()
    p = pairs[kept[pairs.a] & kept[pairs.b]]
    cols = {c: gdf[c].to_numpy() for c in ("feature_id", "source", "feature_type")}
    out = {f"{c}_{s}": v[p[s].to_numpy()] for c, v in cols.items() for s in ("a", "b")}
    return Candidate.conform(pd.DataFrame(out | {"distance_m": p.distance_m.to_numpy()}))


def combine(
    datasets: list[gpd.GeoDataFrame], sources: list[str], near_m: float, candidate_m: float
) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Conformed datasets of several sources -> their shared columns in one table with the cross-source duplicates
    (rows: the sum of the datasets'), and the pairs within candidate_m of records still kept."""
    names = [c.name for c in DrinkingWater.columns()]
    gdf = gpd.GeoDataFrame(pd.concat([d[names] for d in datasets], ignore_index=True), crs=4326)
    p = cross_pairs(gdf, candidate_m, sources)
    gdf[["duplicate_of", "dup_rule", "kept"]] = link(gdf, p, near_m, sources)
    return DrinkingWater.conform(gdf), candidates(gdf, p)
