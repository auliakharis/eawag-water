"""Uncertainty of the hybrid model (v2): Monte Carlo draws of its uncertain inputs, the allocation rerun per draw.

The hybrid gives one estimate, with the downscaling range and fixed upper / lower scenarios as bounds. Here every
uncertain input is drawn jointly, `UNC_DRAWS` times, and each draw reruns the allocation (hybrid.allocate), so the
spread of a unit's at-least-basic figure across draws is its uncertainty. Per draw:

- downscaling steepness b ~ uniform on the hybrid's range [b_lo, b_hi] (downscale.py), the country levels solved
  again so each country keeps JMP's national on-premises share;
- walk: triangular per parameter (`UNC_WALK`: speed, queuing, detour), reach 417-1,042 m;
- capacity: one log-uniform factor on the Sphere capacities (`UNC_CAPACITY`): they are planning standards, not
  measured yields;
- functionality and JMP class of the points stating none: the rate of their group (class / feature type x country)
  drawn from its beta posterior (the empirical-Bayes prior of hybrid.rate, `SHRINK` pseudo-records), then each point
  functional and improved or not (Bernoulli). Points stating them keep them;
- unmapped access points (`completeness`): per country, Chapman's capture-recapture estimate from the two most
  overlapping sources (cross-source duplicates = points seen by both), drawn from its normal approximation; countries
  with fewer than `UNC_MIN_OVERLAP` shared points take the ratio of a country that has one (drawn, weighted by
  mapped points). The missing points are placed on population cells in proportion to the people without water on
  premises, with the class and status rates of a mapped point of the same country.

Capture-recapture assumes the sources map independently. They do not (WPdx ingests mWater surveys, both survey the
same programmes), which inflates the overlap and makes the missing count a **lower bound**; points in places no
source surveyed are not counted either.

Fields per stats row (res-6 cell, region), people: `pop_mc_dNN` at least basic in draw NN (additive: any selection
gets its exact quantiles), `n_mc_missing` estimated unmapped access points (mean over draws). After every rollup,
`quantiles` adds `pop_mc_q05`, `_q50`, `_q95` per unit (not additive: a unit's own quantiles).
"""

import itertools
import logging

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from scipy.special import expit

from water_core.dedup import EARTH_M

from . import downscale, hybrid
from .access import chord
from .aggregate import parent
from .config import (
    AP_CLASSES,
    AS_CLASS,
    ASSUMPTIONS,
    SHRINK,
    TYPES,
    UNC_CAPACITY,
    UNC_DRAWS,
    UNC_MAX_MISSING,
    UNC_MIN_OVERLAP,
    UNC_QUANTILES,
    UNC_SEED,
    UNC_WALK,
    WORKERS,
)

log = logging.getLogger(__name__)
DRAWS = [f"pop_mc_d{k:02d}" for k in range(UNC_DRAWS)]
QUANT = {f"pop_mc_{name}": q for name, q in UNC_QUANTILES.items()}
MISSING = "n_mc_missing"


# ---- completeness: unmapped access points per country


def chapman(n1, n2, m):
    """Chapman's estimate of the population size from two samples of n1 and n2 with m in both, and its variance
    (Seber 1970)."""
    n1, n2, m = (np.asarray(x, float) for x in (n1, n2, m))
    n = (n1 + 1) * (n2 + 1) / (m + 1) - 1
    var = (n1 + 1) * (n2 + 1) * (n1 - m) * (n2 - m) / ((m + 1) ** 2 * (m + 2))
    return n, var


def completeness(records: pd.DataFrame, min_overlap: int = UNC_MIN_OVERLAP,
                 max_missing: float = UNC_MAX_MISSING) -> pd.DataFrame:  # fmt: skip
    """Per country with mapped access points: mapped, the pair of sources sharing the most points (a, b), n_a, n_b,
    m (seen by both), seen (by a or b), raw (Chapman's N - seen) and its sd, missing (raw, at most max_missing x
    mapped), method (chapman: m >= min_overlap; pooled: fewer). records: layer, country, seen (`;`-joined sources)."""
    ap = records[records.layer == "access_point"]
    rows = []
    for c, g in ap.groupby("country", sort=True):
        seen = g.seen.str.split(";")
        has = {s: seen.map(lambda x, s=s: s in x).to_numpy() for s in sorted(set(itertools.chain(*seen)))}
        best = max(((a, b, int((has[a] & has[b]).sum())) for a, b in itertools.combinations(has, 2)),
                   key=lambda t: t[2], default=(None, None, 0))  # fmt: skip
        a, b, m = best
        row = {"country": c, "mapped": len(g), "a": a, "b": b, "m": m, "n_a": 0, "n_b": 0, "seen": 0,
               "raw": np.nan, "missing": np.nan, "sd": np.nan, "method": "pooled"}  # fmt: skip
        if a is not None:
            row |= {"n_a": int(has[a].sum()), "n_b": int(has[b].sum()), "seen": int((has[a] | has[b]).sum())}
        if m >= min_overlap:
            n, var = chapman(row["n_a"], row["n_b"], m)
            raw = float(max(n - row["seen"], 0))
            row |= {
                "raw": raw,
                "missing": min(raw, max_missing * len(g)),
                "sd": float(np.sqrt(var)),
                "method": "chapman",
            }
        rows.append(row)
    cols = ["mapped", "a", "b", "m", "n_a", "n_b", "seen", "raw", "missing", "sd", "method"]
    return pd.DataFrame(rows, columns=["country", *cols]).set_index("country")


def draw_missing(comp: pd.DataFrame, rng: np.random.Generator, max_missing: float = UNC_MAX_MISSING) -> pd.Series:
    """Unmapped access points per country in one draw (integers): chapman countries from N(raw, sd), the uncapped
    estimate, then within [0, max_missing x mapped] (a capped country stays near its cap rather than clipping its
    spread at 0); the others at the missing / mapped ratio of a chapman country drawn in proportion to its mapped
    points (none if there is none)."""
    ok = comp.method == "chapman"
    out = pd.Series(0.0, index=comp.index)
    out[ok] = np.clip(rng.normal(comp.raw[ok], comp.sd[ok]), 0, max_missing * comp.mapped[ok])
    if ok.any() and (~ok).any():
        ratio = (comp.missing[ok] / comp.mapped[ok]).to_numpy()
        w = comp.mapped[ok].to_numpy(float)
        out[~ok] = comp.mapped[~ok] * rng.choice(ratio, (~ok).sum(), p=w / w.sum())
    whole = np.floor(out)
    return (whole + (rng.random(len(out)) < out - whole)).astype(int)  # stochastic rounding keeps the mean


# ---- status: group rates from their posterior, then each point


def rate_draw(value: pd.Series, known: dict[str, float], groups: list[pd.Series], rng: np.random.Generator,
              k: float = SHRINK) -> np.ndarray:  # fmt: skip
    """Per record, the rate of its finest group (e.g. class x country) in one draw: beta posterior of the records
    stating one, with k pseudo-records at the parent's empirical-Bayes mean (hybrid.rate's mean). One value per
    group, so the records of a group move together."""
    x = value.map(known)
    has = x.notna()
    prior = np.full(len(value), np.clip(x[has].mean() if has.any() else 0.5, 1e-3, 1 - 1e-3))
    for depth in range(1, len(groups) + 1):
        key = groups[:depth]
        stats = x[has].groupby([g[has] for g in key]).agg(["sum", "count"])
        idx = pd.MultiIndex.from_arrays(key) if depth > 1 else pd.Index(key[0])
        s, n = (stats[c].reindex(idx).fillna(0).to_numpy() for c in ("sum", "count"))
        a, b = s + k * prior, n - s + k * (1 - prior)
        prior = np.clip(a / (a + b), 1e-3, 1 - 1e-3)
    codes = idx.factorize()[0]
    first = np.unique(codes, return_index=True)[1]
    return rng.beta(a[first], b[first])[codes]


def status(records: pd.DataFrame, code: np.ndarray, rng: np.random.Generator):
    """Per record in one draw: class capacity (0: not an access point), and the probabilities of being functional
    and improved (stated, else its group's drawn rate), and its group's drawn rates (for missing points like it)."""
    cls = pd.Series([AS_CLASS.get(TYPES[c], TYPES[c]) for c in code], index=records.index)
    cap = cls.map({c: ASSUMPTIONS[c][1] for c in AP_CLASSES}).fillna(0).to_numpy(float)
    f_rate = rate_draw(records.availability, hybrid.FUNCTIONAL, [cls, records.country], rng)
    i_rate = rate_draw(records.jmp_class, hybrid.IMPROVED, [records.feature_type, records.country], rng)
    f = records.availability.map(hybrid.FUNCTIONAL).to_numpy(float)
    i = records.jmp_class.map(hybrid.IMPROVED).to_numpy(float)
    return cap, np.where(np.isnan(f), f_rate, f), np.where(np.isnan(i), i_rate, i), f_rate, i_rate


# ---- geometry helpers


def near(tree: cKDTree, cells: np.ndarray, q: np.ndarray, r_m: float):
    """(cell, query point, great-circle m) of every cell within r_m of a query point (xyz; tree: of the cells)."""
    lists = tree.query_ball_point(q, chord(r_m), workers=WORKERS, return_sorted=False)
    n = np.fromiter(map(len, lists), np.int64, len(lists))
    i = np.fromiter(itertools.chain.from_iterable(lists), np.int64, n.sum())
    j = np.repeat(np.arange(len(q)), n)
    c = np.linalg.norm(cells[i] - q[j], axis=1)
    return i, j, 2 * EARTH_M * np.arcsin(np.minimum(c / (2 * EARTH_M), 1))


def walk_bounds() -> tuple[float, float]:
    """Shortest and longest reach of the drawn walks (m)."""
    lo = {k: v[0] for k, v in UNC_WALK.items()} | {
        "queue_min": UNC_WALK["queue_min"][2],
        "detour": UNC_WALK["detour"][2],
    }
    hi = {k: v[2] for k, v in UNC_WALK.items()} | {
        "queue_min": UNC_WALK["queue_min"][0],
        "detour": UNC_WALK["detour"][0],
    }
    return hybrid.reach(**lo), hybrid.reach(**hi)


def triangular(rng: np.random.Generator, lo: float, mode: float, hi: float) -> float:
    return float(lo if lo == hi else rng.triangular(lo, mode, hi))


class Places:
    """Draws population cells per country in proportion to a weight (missing points)."""

    def __init__(self, country: np.ndarray):
        self.countries, g = np.unique(country, return_inverse=True)
        self.order = np.argsort(g, kind="stable")
        self.start = np.searchsorted(g[self.order], np.arange(len(self.countries) + 1))

    def draw(self, counts: pd.Series, weight: np.ndarray, like: dict[str, np.ndarray],
             rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
        """counts[c] cells of each country c, with replacement, and for each a record drawn from like[c] (the
        country's mapped access points): (cell index, record index)."""
        cells, tmpl = [], []
        for c, n in counts[counts > 0].items():
            k = np.searchsorted(self.countries, c)
            if k == len(self.countries) or self.countries[k] != c:
                continue  # no population cells (e.g. no HRSL data)
            idx = self.order[self.start[k] : self.start[k + 1]]
            cw = np.cumsum(weight[idx])
            if cw[-1] <= 0:
                continue
            cells.append(idx[np.minimum(np.searchsorted(cw, rng.random(n) * cw[-1], side="right"), len(idx) - 1)])
            tmpl.append(rng.choice(like[c], n))
        if not cells:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        return np.concatenate(cells), np.concatenate(tmpl).astype(np.int64)


# ---- the draws


def run(cells: np.ndarray, pts: np.ndarray, records: pd.DataFrame, pop: np.ndarray, country: np.ndarray,
        z: np.ndarray, pop_jmp: np.ndarray, table: pd.DataFrame, fit: downscale.Fit, rows: np.ndarray, n_rows: int,
        draws: int = UNC_DRAWS, seed: int = UNC_SEED) -> tuple[dict[str, np.ndarray], dict]:  # fmt: skip
    """Per stats row (rows: row of each cell, 0..n_rows-1): DRAWS (at least basic, people, 0 outside the JMP
    countries) and MISSING; settings and per-country completeness for regions.json. cells, pts: xyz; z: log10
    density (downscale.density); table: JMP; fit: the hybrid's downscaling fit; records: with code, seen."""
    assert draws == len(DRAWS), "UNC_DRAWS sets the catalogue's draw fields"
    rng = np.random.default_rng(seed)
    code = records.code.to_numpy()
    comp = completeness(records)
    log.info("completeness: %s; estimated unmapped access points %.0f (%.0f mapped)",
             comp.method.value_counts().to_dict(), comp.missing.sum(), comp.mapped.sum())  # fmt: skip

    # on premises: country levels solved on cells binned by (country, z to 0.01), as downscale.fit
    binned = downscale.bins(z, pop, country, table.prop_u)
    countries = pd.Index(sorted(set(country)))
    gb, gc = countries.get_indexer(binned.country), countries.get_indexer(country)
    target = table.imp_prem_t.reindex(countries).to_numpy(float) / 100
    jmp_ok = pop_jmp > 0

    # pairs of the mapped access points at the longest walk, nearest first: a draw's walk is a prefix
    r_lo, r_hi = walk_bounds()
    cls = np.array([AS_CLASS.get(TYPES[c], TYPES[c]) in AP_CLASSES for c in code])
    use = np.flatnonzero(cls)
    i0, j0, d0 = hybrid.pairs(cells, pts[use], r_hi)
    order = np.argsort(d0, kind="stable")
    i0, j0, d0 = i0[order], j0[order], d0[order].astype(np.float32)
    del order
    tree = cKDTree(cells)
    places = Places(country)
    ap_idx = np.flatnonzero(cls)
    like = {c: ap_idx[p] for c, p in pd.Series(ap_idx).groupby(records.country.to_numpy()[cls]).indices.items()}

    out = np.zeros((draws, n_rows))
    missing_rows = np.zeros(n_rows)
    params = []
    for k in range(draws):
        b = float(rng.uniform(fit.b_lo, fit.b_hi))
        a = downscale.levels(
            b, binned.z.to_numpy(float), binned["pop"].to_numpy(float), gb, np.nan_to_num(target, nan=0.5)
        )
        prem = np.where(np.isnan(target[gc]), 0.0, expit(a[gc] + b * z) * pop) * jmp_ok
        demand = np.where(jmp_ok, pop_jmp - prem, pop)
        walk = {p: triangular(rng, *v) for p, v in UNC_WALK.items()}
        r = hybrid.reach(**walk)
        factor = float(np.exp(rng.uniform(*np.log(UNC_CAPACITY))))
        cap0, pf, pi, f_rate, i_rate = status(records, code, rng)
        alive = (rng.random(len(records)) < pf) & (rng.random(len(records)) < pi)
        cap = (cap0 * factor * alive)[use]

        # missing points: cells by off-premises demand, like a mapped point of the country (class, status rates)
        n_miss = draw_missing(comp, rng)
        at, tmpl = places.draw(n_miss, demand, like, rng)
        syn_cap = cap0[tmpl] * factor * (rng.random(len(at)) < f_rate[tmpl]) * (rng.random(len(at)) < i_rate[tmpl])
        si, sj, sd = near(tree, cells, cells[at], r)

        n = np.searchsorted(d0, r, side="right")
        i = np.concatenate([i0[:n], si])
        j = np.concatenate([j0[:n], len(use) + sj])
        w = hybrid.decay(np.concatenate([d0[:n], sd]).astype(float), r)
        c = np.concatenate([cap, syn_cap])
        keep = (w > 0) & (c[j] > 0)
        served = hybrid.allocate(demand, i[keep], j[keep], w[keep], c)
        out[k] = np.bincount(rows, np.where(jmp_ok, prem + served, 0.0), n_rows)
        missing_rows += np.bincount(rows[at], minlength=n_rows)
        params.append({"b": round(b, 3), "reach_m": round(r), "capacity": round(factor, 3),
                       "missing": int(n_miss.sum()), "placed": len(at), "supply": round(float(c.sum()))})  # fmt: skip
        log.info("draw %d: b %.2f, reach %.0f m, capacity x%.2f, %d missing points, at least basic %.1f %%",
                 k, b, r, factor, len(at), 100 * out[k].sum() / max(pop_jmp.sum(), 1))  # fmt: skip

    fields = {f: out[k] for k, f in enumerate(DRAWS)} | {MISSING: missing_rows / draws}
    info = {
        "draws": draws, "seed": seed, "walk": {p: list(v) for p, v in UNC_WALK.items()},
        "reach_m": [round(r_lo), round(r_hi)], "capacity": list(UNC_CAPACITY), "b": [round(fit.b_lo, 3), round(fit.b_hi, 3)],
        "quantiles": UNC_QUANTILES, "min_overlap": UNC_MIN_OVERLAP, "max_missing": UNC_MAX_MISSING,
        "per_draw": params,
        "completeness": {c: {"mapped": int(r.mapped), "pair": [r.a, r.b] if isinstance(r.a, str) else None, "n_a": int(r.n_a),
                             "n_b": int(r.n_b), "m": int(r.m), "missing": None if np.isnan(r.missing) else round(r.missing),
                             "raw": None if np.isnan(r.raw) else round(r.raw),
                             "method": r.method} for c, r in comp.iterrows()},
    }  # fmt: skip
    return fields, info


def rows(cell: np.ndarray, region: np.ndarray, res: int) -> tuple[np.ndarray, pd.MultiIndex]:
    """Stats row (res-`res` parent, region) of every population cell, and the rows' index (cell, region)."""
    idx = pd.MultiIndex.from_arrays([parent(cell, res), np.asarray(region, np.int64)], names=["cell", "region"])
    codes, uniq = idx.factorize()
    return codes, uniq.set_names(idx.names)  # factorize drops the names


def quantiles(t: pd.DataFrame, drop: bool = False) -> pd.DataFrame:
    """The units' own quantiles of at least basic (QUANT) from their draw columns; drop: without the draws."""
    q = np.quantile(t[DRAWS].to_numpy(float), list(QUANT.values()), axis=1) if len(t) else np.zeros((len(QUANT), 0))
    out = t.assign(**{name: q[k] for k, name in enumerate(QUANT)})
    return out.drop(columns=DRAWS) if drop else out
