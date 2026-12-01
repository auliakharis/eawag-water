"""Regional and global aggregation of country estimates, following JMP methodology 2017, section 5.

* Countries lacking an estimate are imputed with the population-weighted average of their "master
  region" (M49 level-2 groups, see ingest.un.read_m49). Imputed values are never reported nationally.
* Basic-type indicators: group share = population-weighted mean of actual + imputed country shares,
  reported only if countries with actual data hold >= 50 % of the group population.
* Safely managed drinking water: the three elements (on premises, available, free from contamination)
  are aggregated as ratios among the population using improved sources (coverage >= 30 % of that
  population), multiplied by the group's improved share, and safely managed = min(elements) (min of
  two if premises or availability is unavailable). Computed for urban and rural, total = weighted.
* Safely managed sanitation is aggregated as a basic-type indicator with a 30 % threshold -- a
  simplification of the JMP sewer/on-site split (documented deviation).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .served import area_population

BASIC_VARS = ["wat_basal", "wat_lim", "wat_unimp", "wat_ns", "wat_pip", "wat_imp_npip",
              "san_basal", "san_lim", "san_unimp", "san_ns", "san_sew", "san_sep", "san_othimp",
              "hyg_bas", "hyg_lim", "hyg_ns"]
SM_ELEMENTS = ["wat_imp_prem", "wat_imp_av", "wat_imp_qual"]
GROUPINGS = ["region_sdg", "region_who", "region_unicef_programme", "region_income", "region_ldc",
             "region_lldc", "region_sids", "region_fragileoecdany", "world"]


def _impute(df: pd.DataFrame, value: str, weight: str, master: str) -> pd.Series:
    """Fill missing `value` with the `weight`-weighted mean of the master region, then of the world."""
    def wmean(g):
        ok = g[value].notna() & g[weight].gt(0)
        return np.average(g.loc[ok, value], weights=g.loc[ok, weight]) if ok.any() else np.nan
    reg = df.groupby(["year", master]).apply(wmean, include_groups=False).rename("reg")
    glob = df.groupby("year").apply(wmean, include_groups=False).rename("glob")
    filled = df.join(reg, on=["year", master]).join(glob, on="year")
    return filled[value].fillna(filled["reg"]).fillna(filled["glob"])


def aggregate(estimates: pd.DataFrame, master: pd.Series, groupings=GROUPINGS,
              basic_threshold: float = 0.5, sm_threshold: float = 0.3) -> pd.DataFrame:
    """Aggregate a wide country table (ingest.jmp.read_estimates schema) to groups.

    master: Series iso3 -> master region used for imputation.
    Returns one row per grouping x group x year with <var>_<area> shares (%), pop_<area> (persons),
    and coverage_<var>_<area> (share of the relevant population with actual data).
    """
    pops = area_population(estimates)
    extra = {"world": "World",
             "master": estimates["iso3"].map(master).fillna(estimates["region_sdg"]).fillna("unassigned")}
    for a in "urt":
        extra[f"pop_{a}"] = pops[f"pop_{a}"].fillna(0)  # territories without an urban split weigh 0 in u/r
        extra[f"wat_imp_{a}"] = estimates[f"wat_basal_{a}"] + estimates[f"wat_lim_{a}"]
    est = estimates.assign(**extra)

    # --- impute basic-type shares and SM element ratios country by country
    cols: dict[str, pd.Series] = {}
    for a in "urt":
        cols[f"pop_{a}"] = est[f"pop_{a}"]
        weighted = est.assign(_w=est[f"pop_{a}"])
        for v in BASIC_VARS + ["wat_imp", "san_sm"]:
            col = f"{v}_{a}"
            if col not in est:
                continue
            cols[f"has_{col}"] = est[col].notna()
            cols[col] = _impute(weighted, col, "_w", "master")
        imp_pop = cols[f"wat_imp_{a}"] / 100 * est[f"pop_{a}"]
        cols[f"imppop_{a}"] = imp_pop
        for e in SM_ELEMENTS:
            col = f"{e}_{a}"
            ratio = est[col] / est[f"wat_imp_{a}"]
            cols[f"has_{col}"] = ratio.notna()
            cols[f"ratio_{col}"] = _impute(est.assign(_ratio=ratio, _w=imp_pop), "_ratio", "_w", "master")
    imputed = pd.concat([est[["iso3", "year", "master"] + [g for g in groupings if g in est]], pd.DataFrame(cols)], axis=1)

    rows = []
    for g in groupings:
        if g not in imputed:
            continue
        for (grp, year), d in imputed.dropna(subset=[g]).groupby([g, "year"]):
            rec = {"grouping": g, "region": grp, "year": year, "n_countries": len(d)}
            for a in "urt":
                pop = d[f"pop_{a}"]
                rec[f"pop_{a}"] = pop.sum()
                for v in BASIC_VARS + ["wat_imp", "san_sm"]:
                    col = f"{v}_{a}"
                    if col not in d:
                        continue
                    cov = pop[d[f"has_{col}"]].sum() / pop.sum() if pop.sum() else np.nan
                    thr = sm_threshold if v == "san_sm" else basic_threshold
                    share = np.average(d[col], weights=pop) if pop.sum() and d[col].notna().all() else np.nan
                    rec[f"coverage_{col}"] = cov
                    rec[col] = share if cov >= thr else np.nan
                imp_pop = d[f"imppop_{a}"]
                elems = {}
                for e in SM_ELEMENTS:
                    col = f"{e}_{a}"
                    cov = imp_pop[d[f"has_{col}"]].sum() / imp_pop.sum() if imp_pop.sum() else np.nan
                    ratio = np.average(d[f"ratio_{col}"], weights=imp_pop) if imp_pop.sum() and d[f"ratio_{col}"].notna().all() else np.nan
                    rec[f"coverage_{col}"] = cov
                    elems[e] = ratio * rec.get(f"wat_imp_{a}", np.nan) if cov >= sm_threshold else np.nan
                    rec[col] = elems[e]
                q, p_, av = elems["wat_imp_qual"], elems["wat_imp_prem"], elems["wat_imp_av"]
                rec[f"wat_sm_{a}"] = np.nan if (np.isnan(q) or (np.isnan(p_) and np.isnan(av))) else np.nanmin([q, p_, av])
            # total safely managed water as urban/rural weighted average where both exist (JMP 5.3)
            if not np.isnan(rec["wat_sm_u"]) and not np.isnan(rec["wat_sm_r"]):
                rec["wat_sm_t"] = (rec["wat_sm_u"] * rec["pop_u"] + rec["wat_sm_r"] * rec["pop_r"]) / rec["pop_t"]
            rows.append(rec)
    out = pd.DataFrame(rows)
    out["pop_t_thousands"] = out["pop_t"] / 1000
    return out
