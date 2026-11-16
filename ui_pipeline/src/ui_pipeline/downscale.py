"""Downscaling of JMP's national on-premises share to population cells along population density.

JMP gives per country one number free of any urban definition (the national share `imp_prem_t`) and an urban and a
rural value under that country's own definition of urban, which no grid reproduces. Model, per cell i of country c:

    prem_i = expit(a_c + b z_i),   z_i = log10 of the 1 km HRSL density (people / km2) around the cell

- a_c (level) is solved per country so the population-weighted mean of prem_i equals JMP's national share exactly:
  country totals stay definition-free.
- b (steepness) is one value for all countries, fitted to JMP's urban and rural values (population-weighted squared
  error over the countries with both), where "urban" is approximated by the densest cells holding JMP's urban share
  `prop_u`. Pooling across countries makes it far less sensitive to any one country's definition than a mask per
  country. The **range** [b_lo, b_hi] holds the steepnesses fitting almost as well (RMSE <= TOLERANCE x the best):
  the spread of every downscaled figure between its ends is the downscaling uncertainty.

The fit runs on cells binned by (country, z to 0.01, urban proxy), which changes the national means by far less than
0.01 pp. To be refitted against DHS clusters (on-premises water at known locations) when available.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import rasterio
from scipy.optimize import minimize_scalar
from scipy.special import expit

from .config import DOWNSCALE_TOLERANCE

B_MAX = 6.0  # largest steepness considered (odds x 10^6 per 10x density)


@dataclass
class Fit:
    b: float  # best steepness per log10 density
    b_lo: float  # flattest within tolerance
    b_hi: float  # steepest within tolerance
    rmse: float  # of JMP's urban and rural shares (0-1), at b
    rmse_flat: float  # at b = 0 (the national share everywhere)

    def info(self) -> dict:
        return {"b": round(self.b, 3), "b_lo": round(self.b_lo, 3), "b_hi": round(self.b_hi, 3),
                "rmse_pp": round(100 * self.rmse, 1), "rmse_flat_pp": round(100 * self.rmse_flat, 1),
                "tolerance": DOWNSCALE_TOLERANCE}  # fmt: skip


def density(path, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """log10 of the density grid (people / km2, WGS84) at each point, at least 0 (1 / km2)."""
    with rasterio.open(path) as src:
        grid, t = src.read(1), src.transform
    row = np.clip(((np.asarray(lat) - t.f) / t.e).astype(int), 0, grid.shape[0] - 1)
    col = np.clip(((np.asarray(lon) - t.c) / t.a).astype(int), 0, grid.shape[1] - 1)
    return np.log10(np.maximum(np.nan_to_num(grid[row, col]), 1.0))


def levels(b: float, z: np.ndarray, w: np.ndarray, group: np.ndarray, target: np.ndarray, iters: int = 60):
    """Per group g, the level a_g with sum_i w_i expit(a_g + b z_i) / sum_i w_i = target_g (bisection, all groups at
    once). group: index per row (0..len(target)-1); target in (0, 1)."""
    n = len(target)
    lo, hi = np.full(n, -40.0), np.full(n, 40.0)
    total = np.bincount(group, w, n)
    t = np.clip(target, 1e-6, 1 - 1e-6)
    for _ in range(iters):
        a = (lo + hi) / 2
        mean = np.bincount(group, w * expit(a[group] + b * z), n) / np.where(total > 0, total, 1)
        below = mean < t
        lo, hi = np.where(below, a, lo), np.where(below, hi, a)
    return (lo + hi) / 2


def bins(z: np.ndarray, pop: np.ndarray, country: np.ndarray, prop_u: pd.Series) -> pd.DataFrame:
    """Population per (country, z to 0.01), densest first, with the urban proxy: the densest bins holding prop_u (%)
    of the country's population (a bin is urban if the share before it is below prop_u)."""
    df = pd.DataFrame({"country": country, "z": np.round(z, 2), "pop": pop})
    b = df.groupby(["country", "z"], sort=False)["pop"].sum().reset_index()
    b = b.sort_values(["country", "z"], ascending=[True, False], ignore_index=True)
    total = b.groupby("country")["pop"].transform("sum")
    before = (b.groupby("country")["pop"].cumsum() - b["pop"]) / total.where(total > 0, 1)
    b["urban"] = (before < b.country.map(prop_u / 100)).fillna(False).astype(bool)
    return b


def fit(binned: pd.DataFrame, jmp: pd.DataFrame, tolerance: float = DOWNSCALE_TOLERANCE) -> Fit:
    """The steepness fitting JMP's urban and rural on-premises shares best, and the range within tolerance.
    binned: `bins`; jmp: imp_prem_t, imp_prem_u, imp_prem_r (%) by country."""
    ok = jmp.index[jmp.imp_prem_t.notna() & jmp.imp_prem_u.notna() & jmp.imp_prem_r.notna()]
    d = binned[binned.country.isin(ok)].reset_index(drop=True)
    countries = pd.Index(sorted(d.country.unique()))
    g = countries.get_indexer(d.country)
    gu = g * 2 + d.urban.to_numpy(int)  # (country, urban) cells
    target = jmp.imp_prem_t.reindex(countries).to_numpy() / 100
    want = np.empty(2 * len(countries))
    want[0::2], want[1::2] = (jmp[c].reindex(countries).to_numpy() / 100 for c in ("imp_prem_r", "imp_prem_u"))
    w, z = d["pop"].to_numpy(float), d.z.to_numpy(float)
    weight = np.bincount(g, w, len(countries))

    def rmse(b: float) -> float:
        p = expit(levels(b, z, w, g, target)[g] + b * z)
        pop = np.bincount(gu, w, 2 * len(countries))
        got = np.bincount(gu, w * p, 2 * len(countries)) / np.where(pop > 0, pop, 1)
        err = np.where(pop > 0, (got - want) ** 2, 0).reshape(-1, 2).sum(1) / np.maximum(
            (pop > 0).reshape(-1, 2).sum(1), 1
        )
        return float(np.sqrt(np.average(err, weights=weight)))

    best = minimize_scalar(rmse, bounds=(0, B_MAX), method="bounded", options={"xatol": 1e-3})
    grid = np.linspace(0, B_MAX, 301)
    inside = grid[np.array([rmse(x) for x in grid]) <= tolerance * best.fun]
    return Fit(
        best.x,
        float(min(inside.min(initial=best.x), best.x)),
        float(max(inside.max(initial=best.x), best.x)),
        best.fun,
        rmse(0.0),
    )


def shares(b: float, z: np.ndarray, pop: np.ndarray, country: np.ndarray, national: pd.Series) -> np.ndarray:
    """On-premises share (0-1) per cell at steepness b, each country's population-weighted mean = national (%);
    NaN where the country has none."""
    countries = pd.Index(sorted(set(country)))
    g = countries.get_indexer(country)
    target = national.reindex(countries).to_numpy(float) / 100
    a = levels(b, z, pop, g, np.nan_to_num(target, nan=0.5))
    return np.where(np.isnan(target[g]), np.nan, expit(a[g] + b * z))
