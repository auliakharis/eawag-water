"""Validation of popserved outputs against published JMP figures."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import jmp_rules
from .ingest import jmp

RULE_VARS = ["wat_basal", "wat_lim", "wat_unimp", "wat_ns", "wat_pip", "wat_imp_npip", "wat_imp_prem",
             "wat_imp_av", "wat_imp_qual", "wat_sm", "san_basal", "san_lim", "san_unimp", "san_ns",
             "hyg_bas", "hyg_lim", "hyg_ns"]


def validate_rules(country_files: list[Path], world: pd.DataFrame, variables=RULE_VARS) -> pd.DataFrame:
    """Re-estimate each country from its JMP data points and compare with the published world file.

    Returns one row per country x area x variable with coverage counts and absolute errors (pp).
    """
    rows = []
    for f in country_files:
        iso3 = Path(f).name.split("_")[2]
        est = jmp_rules.estimate_country(jmp.read_data_summary(f), jmp.population_from_estimates(world, iso3))
        ref = world[world["iso3"] == iso3].set_index("year")
        for area in "urt":
            e = est[est["area"] == area].set_index("year")
            for var in variables:
                col = f"{var}_{area}"
                if col not in ref:
                    continue
                r, m = ref[col], e[var].reindex(ref.index)
                d = (m - r).dropna()
                rows.append({
                    "iso3": iso3, "area": area, "var": var,
                    "n_published": int(r.notna().sum()), "n_estimated": int(m.notna().sum()),
                    "n_both": len(d), "only_published": int((r.notna() & m.isna()).sum()),
                    "only_estimated": int((m.notna() & r.isna()).sum()),
                    "mae": d.abs().mean() if len(d) else np.nan,
                    "max_abs_err": d.abs().max() if len(d) else np.nan,
                })
    return pd.DataFrame(rows)


def summarise_rules(res: pd.DataFrame) -> pd.DataFrame:
    g = res.groupby("var")
    return pd.DataFrame({
        "countries": g["iso3"].nunique(),
        "country_years_published": g["n_published"].sum(),
        "country_years_matched": g["n_both"].sum(),
        "coverage_pct": 100 * g["n_both"].sum() / g["n_published"].sum(),
        "mae_pp": g.apply(lambda d: np.average(d["mae"].fillna(0), weights=d["n_both"]) if d["n_both"].sum() else np.nan),
        "max_abs_err_pp": g["max_abs_err"].max(),
        "share_within_0_5pp": g.apply(lambda d: ((d["max_abs_err"] <= 0.5) | (d["n_both"] == 0)).mean()),
    }).round(4)


def validate_aggregates(computed: pd.DataFrame, regions: pd.DataFrame, region_col: str, variables) -> pd.DataFrame:
    """Compare computed regional shares (%) with the JMP regions file for matching region names."""
    ref = regions.rename(columns={"region": region_col})
    m = computed.merge(ref, on=[region_col, "year"], suffixes=("", "_jmp"))
    rows = []
    for v in variables:
        if v in m and f"{v}_jmp" in m:
            d = (m[v] - m[f"{v}_jmp"]).dropna()
            rows.append({"var": v, "n": len(d), "mae_pp": d.abs().mean(), "max_abs_err_pp": d.abs().max()})
    return pd.DataFrame(rows)
