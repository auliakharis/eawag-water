"""Re-implementation of the WHO/UNICEF JMP estimation rules.

Reference: JMP (2018) Methodology: 2017 update & SDG baselines, sections 3.1-3.6.

Primary indicators and ratios are estimated separately for urban and rural areas (or nationally when no
urban/rural split exists) from national data points (surveys, censuses, administrative data):

  Interpolation (within the years covered by data)
    1. points spanning >= 5 years  -> ordinary least squares linear regression
    2. points spanning  < 5 years  -> simple average
  Extrapolation (outside the data years, only with >= 2 points)
    3. forwards 2 years from the latest point and backwards 2 years from the earliest
    4. estimates are bounded to [0, 100]
    5. a single data point is not extrapolated
  Extension
    6. the outermost estimate is held constant for a further 4 years in each direction
    7. ... indefinitely if it is >= 99.5 % or <= 0.5 %

Subsets (piped within improved) and ratios are additionally held constant over every year in which the
parent indicator (improved) is estimated -- this reproduces the published 2025 estimates (see
`validation.validate_rules`), although the 2017 methodology text only states it for subsets.

Secondary indicators then combine primary estimates and ratios (water, section 3.4):
  non-piped improved W3 = W1 - W2, unimproved W4 = 100 - W1 - W5 (W5 taken as 0 where it has no
  estimate, matching the published files), at least basic W7 = W1 * RW1,
  limited W6 = W1 - W7, on premises W8 = W1 * RW2, available W9 = W1 * RW3, quality W10 = W1 * RW4,
  safely managed W11 = min(W8, W9, W10) (min of two if W8 or W9 missing; none without W10).
National values are population-weighted averages of urban and rural estimates.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

YEARS = range(2000, 2025)  # JMP 2025 release covers 2000-2024


@dataclass(frozen=True)
class RuleConfig:
    regression_min_span: float = 5.0
    extrapolate_years: int = 2
    extend_years: int = 4
    sticky_high: float = 99.5
    sticky_low: float = 0.5
    lower: float = 0.0
    upper: float = 100.0


DEFAULT = RuleConfig()


def estimate_series(years, values, target_years=YEARS, cfg: RuleConfig = DEFAULT) -> np.ndarray:
    """Apply the JMP interpolation/extrapolation/extension rules to one indicator's data points."""
    y = np.asarray(years, dtype=float)
    v = np.asarray(values, dtype=float)
    keep = ~(np.isnan(y) | np.isnan(v))
    y, v = y[keep], v[keep]
    t = np.asarray(list(target_years), dtype=float)
    out = np.full(t.shape, np.nan)
    if y.size == 0:
        return out

    lo, hi = y.min(), y.max()
    if np.unique(y).size == 1:
        level = v.mean()
        fit = lambda tt: np.full(np.shape(tt), level)  # noqa: E731
        f_lo, f_hi = lo, hi  # rule 5: no extrapolation
    else:
        if hi - lo >= cfg.regression_min_span:
            slope, intercept = np.polyfit(y, v, 1)
            fit = lambda tt: intercept + slope * np.asarray(tt, dtype=float)  # noqa: E731
        else:
            level = v.mean()
            fit = lambda tt: np.full(np.shape(tt), level)  # noqa: E731
        f_lo, f_hi = lo - cfg.extrapolate_years, hi + cfg.extrapolate_years

    clip = lambda x: np.clip(x, cfg.lower, cfg.upper)  # noqa: E731
    inside = (t >= f_lo) & (t <= f_hi)
    out[inside] = clip(fit(t[inside]))

    for edge, beyond in ((f_hi, t > f_hi), (f_lo, t < f_lo)):
        val = float(clip(fit(np.array([edge])))[0])
        sticky = val >= cfg.sticky_high or val <= cfg.sticky_low
        reach = np.abs(t - edge) <= cfg.extend_years
        out[beyond & (reach | sticky)] = val
    return out


# --------------------------------------------------------------------------- country estimation

WATER_PRIMARY = ("imp", "pip", "ns")
WATER_RATIOS = ("30min", "premises", "available", "quality")


def _series(points: pd.DataFrame, var: str, area: str, years, cfg) -> np.ndarray:
    p = points[(points["var"] == var) & (points["area"] == area)]
    return estimate_series(p["year"], p["value"], years, cfg)


def _fill_within(sub: np.ndarray, parent: np.ndarray) -> np.ndarray:
    """Extend a subset indicator (e.g. piped) to every year where its parent (improved) is estimated."""
    s = pd.Series(sub)
    if s.notna().any():
        s = s.ffill().bfill()
    return np.where(np.isnan(parent), np.nan, s.to_numpy())


def estimate_water_area(points: pd.DataFrame, area: str, years=YEARS, cfg: RuleConfig = DEFAULT,
                        base: dict | None = None) -> pd.DataFrame:
    """Drinking-water ladder for one area ('u', 'r' or 't') from used data points of service 'w'.

    `base` optionally supplies the primary series (imp, pip, ns) -- used for national estimates where
    a ratio (e.g. water quality from a regulator) exists only nationally while improved/piped/surface
    water are urban/rural-weighted.
    """
    est = {v: _series(points, v, area, years, cfg) for v in WATER_PRIMARY + WATER_RATIOS}
    if base is not None:
        est.update(base)
    imp, ns = est["imp"], est["ns"]
    pip = _fill_within(np.minimum(est["pip"], imp), imp)  # piped is a subset of improved
    for ratio in WATER_RATIOS:  # ratios are held constant to every year with an improved estimate
        est[ratio] = _fill_within(est[ratio], imp)
    rw2 = est["premises"]
    rw1 = np.where(np.isnan(est["30min"]), np.nan, np.fmax(est["30min"], rw2))  # on premises => within 30 min
    with np.errstate(invalid="ignore"):
        basal = imp * rw1 / 100
        prem, av, qual = imp * rw2 / 100, imp * est["available"] / 100, imp * est["quality"] / 100
        # needs quality plus at least one of premises/availability; fmin ignores a single missing element
        sm = np.where(np.isnan(qual) | (np.isnan(prem) & np.isnan(av)), np.nan, np.fmin(np.fmin(prem, av), qual))
    return pd.DataFrame({
        "year": list(years), "area": area,
        "wat_imp": imp, "wat_pip": pip, "wat_imp_npip": imp - pip, "wat_ns": ns,
        "wat_unimp": np.clip(100 - imp - np.nan_to_num(ns), 0, 100),  # missing surface water counts as 0
        "wat_basal": basal, "wat_lim": imp - basal,
        "wat_imp_prem": prem, "wat_imp_av": av, "wat_imp_qual": qual, "wat_sm": sm,
    })


def estimate_sanitation_area(points: pd.DataFrame, area: str, years=YEARS, cfg: RuleConfig = DEFAULT,
                             base: dict | None = None) -> pd.DataFrame:
    """Basic sanitation ladder (improved, shared, open defecation); safely managed needs treatment data."""
    est = {v: _series(points, v, area, years, cfg) for v in ("imp", "ns", "shared")}
    if base is not None:
        est.update(base)
    imp, ns = est["imp"], est["ns"]
    shared = _fill_within(est["shared"], imp)  # % of improved-facility users who share
    with np.errstate(invalid="ignore"):
        lim = imp * shared / 100
    return pd.DataFrame({
        "year": list(years), "area": area, "san_imp": imp, "san_ns": ns,
        "san_unimp": np.clip(100 - imp - np.nan_to_num(ns), 0, 100), "san_lim": lim, "san_basal": imp - lim,
    })


def estimate_hygiene_area(points: pd.DataFrame, area: str, years=YEARS, cfg: RuleConfig = DEFAULT,
                          base: dict | None = None) -> pd.DataFrame:
    """Hygiene ladder: facility on premises (fac) and facility with water and soap (ws, basic)."""
    fac = _series(points, "fac", area, years, cfg)
    if base is not None and "fac" in base:
        fac = base["fac"]
    bas = _series(points, "ws", area, years, cfg)  # basic is estimated directly, not bounded by `fac`
    return pd.DataFrame({"year": list(years), "area": area, "hyg_fac": fac, "hyg_bas": bas,
                         "hyg_lim": fac - bas, "hyg_ns": 100 - fac})


ESTIMATORS = {"w": estimate_water_area, "s": estimate_sanitation_area, "h": estimate_hygiene_area}
# primary series that feed a national fallback estimate (name in estimator -> output column)
PRIMARIES = {"w": {"imp": "wat_imp", "pip": "wat_pip", "ns": "wat_ns"},
             "s": {"imp": "san_imp", "ns": "san_ns"},
             "h": {"fac": "hyg_fac"}}


def estimate_country(data_points: pd.DataFrame, population: pd.DataFrame, services=("w", "s", "h"),
                     years=YEARS, cfg: RuleConfig = DEFAULT, used_only: bool = True) -> pd.DataFrame:
    """JMP-style estimates for one country.

    data_points: output of ingest.jmp.read_data_summary (or the same schema built from new surveys).
    population : columns year, pct_urban (0-100).
    Returns one row per year x area (u, r, t) with wat_*/san_*/hyg_* percentages.
    """
    pts = data_points[data_points["used"]] if used_only else data_points
    pct_u = population.set_index("year")["pct_urban"].reindex(list(years)).to_numpy() / 100
    frames = []
    for svc in services:
        p = pts[pts["service"] == svc]
        fn = ESTIMATORS[svc]
        u, r = fn(p, "u", years, cfg), fn(p, "r", years, cfg)
        direct = fn(p, "t", years, cfg)
        value_cols = [c for c in u.columns if c not in ("year", "area")]
        weighted = u[value_cols].to_numpy() * pct_u[:, None] + r[value_cols].to_numpy() * (1 - pct_u[:, None])
        # all-urban or all-rural territories: national == the populated area
        weighted = np.where(pct_u[:, None] >= 0.999, u[value_cols].to_numpy(), weighted)
        weighted = np.where(pct_u[:, None] <= 0.001, r[value_cols].to_numpy(), weighted)
        has_split = (p["area"].isin(["u", "r"])).any()
        t = direct.copy()
        if has_split:
            # national ratio-only data (e.g. regulator quality data) applied to weighted primaries
            w = pd.DataFrame(weighted, columns=value_cols)
            base = {k: w[col].to_numpy() for k, col in PRIMARIES[svc].items()}
            fallback = fn(p, "t", years, cfg, base=base)[value_cols].to_numpy()
            t[value_cols] = np.where(np.isnan(weighted), fallback, weighted)
        if svc == "w":  # national safely managed from the combined national elements
            prem, av, qual = (t[c].to_numpy() for c in ("wat_imp_prem", "wat_imp_av", "wat_imp_qual"))
            sm = np.where(np.isnan(qual) | (np.isnan(prem) & np.isnan(av)), np.nan, np.fmin(np.fmin(prem, av), qual))
            t["wat_sm"] = np.where(np.isnan(t["wat_sm"]), sm, t["wat_sm"])
        t["area"] = "t"
        frames.append(pd.concat([u, r, t], ignore_index=True).set_index(["year", "area"]))
    out = pd.concat(frames, axis=1).reset_index()
    return out.sort_values(["area", "year"]).reset_index(drop=True)
