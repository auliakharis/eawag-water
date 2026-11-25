"""Hybrid access model (v2): at least basic = on premises (JMP) + off premises (mapped points).

Per population cell i (H3 res 9) in country c, urban or rural (settlement.calibrated):

- on premises: prem_i = JMP's share with an improved source on premises (piped into dwelling or yard, own wells),
  which mapped points cannot show: JMP's national share downscaled along population density (downscale.py), so each
  country's mean is JMP's national value; its range (flatter / steeper gradient) gives the downscaling uncertainty.
- off premises: the other D_i = (1 - prem_i) pop_i people draw on the mapped access points within a walk of a
  30-minute round trip incl. queuing (JMP basic): `reach` = (30 - queue) / 2 min at walking speed, divided by a
  detour factor for the straight line. Each point j offers its expected improved, functional capacity
  S_j = Sphere capacity x P(functional) x P(improved), the probabilities stated by the record or, where unknown,
  estimated per country and class from the records stating them (`rate`; scenarios bracket them).
- allocation (3SFCA-type floating catchments, Wan et al. 2012, with a capacity limit): a cell splits its unmet
  demand over the points in reach in proportion to w(d_ij) x spare capacity (Gaussian E2SFCA decay, 0 at `reach`);
  a point over capacity rations everyone drawing on it by the same ratio; unmet demand is offered again to the
  points with spare capacity (`ROUNDS`). Nobody is served twice and no point beyond its capacity.

Per cell, people: off (served off premises), full (improved point in reach but its capacity used up), none (no
improved point in reach); prem pop + off + full + none = pop. At least basic = prem pop + off.
"""

import itertools

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from water_core.dedup import EARTH_M

from .access import chord
from .config import AP_CLASSES, AS_CLASS, ASSUMPTIONS, ROUNDS, SHRINK, TYPES, WORKERS

FUNCTIONAL = {"functional": 1.0, "seasonal": 1.0, "non_functional": 0.0}  # JMP basic does not need year-round
IMPROVED = {"improved": 1.0, "unimproved": 0.0, "surface_water": 0.0}


def reach(round_trip_min: float, queue_min: float, speed_kmh: float, detour: float) -> float:
    """One-way straight-line distance (m) of a round trip of round_trip_min minutes incl. queue_min of queuing."""
    return (round_trip_min - queue_min) / 2 * speed_kmh * 1000 / 60 / detour


def rate(value: pd.Series, known: dict[str, float], groups: list[pd.Series], k: float = SHRINK) -> np.ndarray:
    """Per record: its stated value (known[value]), else the mean among records stating one in its group (e.g.
    country and class), shrunk to the mean of its parent group (e.g. class) with k pseudo-records, and that to the
    overall mean (empirical Bayes, beta-binomial)."""
    x = value.map(known)
    has = x.notna()
    prior = pd.Series(x[has].mean(), index=value.index)
    for depth in range(1, len(groups) + 1):
        key = groups[:depth]
        stats = x[has].groupby([g[has] for g in key]).agg(["sum", "count"])
        idx = pd.MultiIndex.from_arrays(key) if depth > 1 else pd.Index(key[0])
        s, n = (stats[c].reindex(idx).fillna(0).to_numpy() for c in ("sum", "count"))
        prior = pd.Series((s + k * prior.to_numpy()) / (n + k), index=value.index)
    return x.fillna(prior).to_numpy(float)


def supply(records: pd.DataFrame, code: np.ndarray, unknown: float | None) -> np.ndarray:
    """Expected improved, functional capacity (people) of each record: Sphere capacity of its access-point class x
    P(functional) x P(improved); 0 for infrastructure (piped networks are in prem). Unknown status / class:
    estimated (`rate`) if unknown is None, else that probability. records: availability, jmp_class, feature_type,
    country."""
    cls = pd.Series([AS_CLASS.get(TYPES[c], TYPES[c]) for c in code], index=records.index)
    ap = cls.isin(AP_CLASSES).to_numpy()
    cap = cls.map({c: ASSUMPTIONS[c][1] for c in AP_CLASSES}).fillna(0).to_numpy(float)
    if unknown is None:
        func = rate(records.availability, FUNCTIONAL, [cls, records.country])
        imp = rate(records.jmp_class, IMPROVED, [records.feature_type, records.country])
    else:
        func = records.availability.map(FUNCTIONAL).fillna(unknown).to_numpy(float)
        imp = records.jmp_class.map(IMPROVED).fillna(unknown).to_numpy(float)
    return np.where(ap, cap * func * imp, 0.0)


def pairs(cells: np.ndarray, points: np.ndarray, r_m: float, batch: int = 1 << 20):
    """(cell, point, great-circle m) of every point within r_m of a cell (xyz arrays)."""
    tree, r = cKDTree(points), chord(r_m)
    ii, jj = [], []
    for s in range(0, len(cells), batch):
        lists = tree.query_ball_point(cells[s : s + batch], r, workers=WORKERS, return_sorted=False)
        n = np.fromiter(map(len, lists), np.int64, len(lists))
        ii.append(np.repeat(np.arange(s, s + len(lists), dtype=np.int32), n))
        jj.append(np.fromiter(itertools.chain.from_iterable(lists), np.int32, n.sum()))
    i, j = np.concatenate(ii), np.concatenate(jj)
    c = np.linalg.norm(cells[i] - points[j], axis=1)
    return i, j, 2 * EARTH_M * np.arcsin(np.minimum(c / (2 * EARTH_M), 1))


def decay(d: np.ndarray, r_m: float) -> np.ndarray:
    """Gaussian E2SFCA weight: 1 at the cell, 0 at r_m and beyond."""
    e = np.exp(-0.5)
    return np.clip((np.exp(-0.5 * (d / r_m) ** 2) - e) / (1 - e), 0, None)


def allocate(demand: np.ndarray, i: np.ndarray, j: np.ndarray, w: np.ndarray, cap: np.ndarray,
             rounds: int = ROUNDS) -> np.ndarray:  # fmt: skip
    """Served per cell: in each round a cell splits its unmet demand over its pairs in proportion to w x spare
    capacity; a point asked for more than its spare capacity serves that share of every request."""
    n, m = len(demand), len(cap)
    served, left = np.zeros(n), cap.astype(float).copy()
    for _ in range(rounds):
        a = w * left[j]
        tot = np.bincount(i, a, n)[i]
        f = np.divide((demand - served)[i] * a, tot, out=np.zeros_like(a), where=tot > 0)
        load = np.bincount(j, f, m)
        ratio = np.divide(np.minimum(left, load), load, out=np.zeros(m), where=load > 0)
        got = f * ratio[j]
        served += np.bincount(i, got, n)
        left = np.maximum(left - np.bincount(j, got, m), 0)
    return np.minimum(served, demand)


def model(cells: np.ndarray, demand: np.ndarray | dict[str, np.ndarray], points: np.ndarray,
          cap: dict[str, np.ndarray], reach_m: dict[str, float]) -> dict:  # fmt: skip
    """Per scenario s (cap: capacity per point, reach_m: walk) and demand variant v (demand: off-premises population
    per cell, or {suffix: demand}), per cell: off_<s><v>, full_<s><v>, none_<s><v> (people). cells, points: xyz.
    The pairs of a walk are computed once for all its scenarios and variants."""
    demands = demand if isinstance(demand, dict) else {"": demand}
    use = np.flatnonzero(np.any([c > 0 for c in cap.values()], axis=0))
    out = {}
    for r in sorted(set(reach_m.values())):
        i, j, d = pairs(cells, points[use], r)
        w = decay(d, r)
        keep = w > 0
        i, j, w = i[keep], j[keep], w[keep]
        for s in (s for s, rs in reach_m.items() if rs == r):
            c = cap[s][use]
            k = c[j] > 0
            in_reach = np.bincount(i[k], minlength=len(cells)) > 0
            for v, dem in demands.items():
                served = allocate(dem, i[k], j[k], w[k], c)
                unmet = dem - served
                out |= {f"off_{s}{v}": served, f"full_{s}{v}": np.where(in_reach, unmet, 0.0),
                        f"none_{s}{v}": np.where(in_reach, 0.0, unmet)}  # fmt: skip
    return out


def walking_adjusted(fields: dict, fraction: np.ndarray) -> dict:
    """Restrict existing off-premises service, without reallocating capacity or changing prem.

    fraction is the HRSL-covered share of this SAME (res-9 cell, admin region).
    Hybrid has no within-cell household assignment: distribute its served off-premises
    people proportionally among that cell's HRSL pixels, then retain covered pixels.
    Thus prem + off*fraction <= prem + off, with no double counting or country scaling.
    Unknown raster population contributes zero to fraction, never removing prem.
    """
    fraction = np.asarray(fraction, float)
    if not np.isfinite(fraction).all() or ((fraction < 0) | (fraction > 1)).any():
        raise ValueError("walking fraction must be finite and in [0, 1]")
    result = {}
    for name, off in fields.items():
        if name.startswith("pop_h_off_"):
            if np.shape(off) != fraction.shape or not np.isfinite(off).all() or (off < 0).any():
                raise ValueError("invalid original Hybrid off-premises counts")
            result[name.replace("pop_h_off_", "pop_hw_off_")] = off * fraction
    validate_walking({**fields, **result})
    return result


def validate_walking(fields):
    """Assert population bounds for every scenario/uncertainty variant at any aggregation."""
    den = np.asarray(fields["pop_jmp"], float)
    for name in fields:
        if not name.startswith("pop_hw_off_"):
            continue
        suffix = "_lo" if name.endswith("_lo") else "_hi" if name.endswith("_hi") else ""
        prem = np.asarray(fields["pop_prem" + suffix], float)
        off = np.asarray(fields[name.replace("pop_hw_off_", "pop_h_off_")], float)
        adjusted = np.asarray(fields[name], float)
        if not all(np.isfinite(x).all() for x in (den, prem, off, adjusted)):
            raise ValueError("nonfinite Hybrid population")
        # Floating accumulation tolerance only; no alteration to the original model.
        tol = 1e-7 + den * 1e-12
        if ((prem < -tol) | (adjusted < -tol) | (adjusted > off + tol)
                | (prem + off > den + tol)).any():
            raise ValueError("expected 0 <= walking-adjusted Hybrid <= Hybrid <= population")
