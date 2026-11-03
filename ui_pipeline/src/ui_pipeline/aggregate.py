"""The stats table: one row per (H3 res-6 cell, region) with point counts and population fields, rolled up to
hexagons, regions, countries and the area. Every rollup sums the same rows, so they add up to the same totals."""

import datetime as dt

import h3.api.basic_int as h3
import numpy as np
import pandas as pd

from .config import AVAILABILITY, BANDS, HEX, INFRA, JMP, RECENT_YEARS, SCENARIOS

POP = ["pop", *(f"pop_{m}_{k}_{s}" for s in SCENARIOS for k in ("ap", "inf") for m in ("within", "served"))]
DIST = [f"pop_d{m}_{k}_{s}" for s in SCENARIOS for k in ("ap", "inf") for m in BANDS]  # nearest in (previous band, m]


def recent_since(today: dt.date) -> str:
    return today.replace(year=today.year - RECENT_YEARS).isoformat()


def counts(points: pd.DataFrame, sources: list[str], since: str) -> pd.DataFrame:
    """Per kept record, its count columns. Access points: n, n_src_*, n_av_*, n_jmp_*, n_recent (observed on or after
    `since`; a partial date such as 2021 counts only if after since's year). Infrastructure per type: n_inf_<type>,
    n_inf_nf_<type> (non-functional)."""
    ap = (points.layer == "access_point").to_numpy()
    cols = {"n": ap.astype(float)}
    for name, col, values in (("src", "source", sources), ("av", "availability", AVAILABILITY), ("jmp", "jmp_class", JMP)):  # fmt: skip
        if unknown := set(points[col][ap]) - set(values):
            raise ValueError(f"{col} values outside {values}: {sorted(unknown)}")
        cols |= {f"n_{name}_{v}": (ap & (points[col] == v)).to_numpy(float) for v in values}
    cols["n_recent"] = (ap & (points.observed.fillna("").str[:10] >= since)).to_numpy(float)
    nf = (points.availability == "non_functional").to_numpy()
    for t in INFRA:  # per type, so the map counts only the enabled types
        cols[f"n_inf_{t}"] = (~ap & (points.feature_type == t).to_numpy()).astype(float)
        cols[f"n_inf_nf_{t}"] = cols[f"n_inf_{t}"] * nf
    return pd.DataFrame(cols, index=points.index)


def parent(cells, res: int) -> np.ndarray:
    """H3 parents at res (bit arithmetic: resolution field, then digits below res set to 7)."""
    c = np.asarray(cells, np.uint64) & np.uint64(~(0xF << 52) & (2**64 - 1))
    return c | np.uint64(res << 52) | np.uint64((1 << 3 * (15 - res)) - 1)


def table(units: pd.DataFrame, pop: dict, points: pd.DataFrame, region: np.ndarray, count_cols: pd.DataFrame,
          bands: dict):  # fmt: skip
    """Rows (res-6 cell, region) -> point counts, POP and DIST. units: cell, region (population cells); pop: POP
    field -> value per unit; bands: <ap|inf>_<scenario> -> distance band per unit (access.band); points: lon, lat
    with their region row `region`."""
    key = [parent(units.cell, max(HEX)), units.region.to_numpy(np.int64)]
    p = pd.DataFrame(pop).groupby(key).sum()
    for name, b in bands.items():
        d = pd.Series(pop["pop"]).groupby([*key, b]).sum().unstack()
        p = p.join(d.reindex(columns=range(len(BANDS))).set_axis([f"pop_d{m}_{name}" for m in BANDS], axis=1))
    cells = np.fromiter(map(h3.latlng_to_cell, points.lat, points.lon, [max(HEX)] * len(points)), np.uint64)
    n = count_cols.groupby([cells, region]).sum()
    t = p.join(n, how="outer").fillna(0.0)
    t.index.names = ["cell", "region"]
    return t[[*n.columns, *POP, *DIST]]


def rollup(t: pd.DataFrame, key) -> pd.DataFrame:
    return t.groupby(key).sum()
