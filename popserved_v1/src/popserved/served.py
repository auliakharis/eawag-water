"""Country-level population served by WASH service level (top-down control totals).

population_served[c, area, year, indicator] = share[c, area, year, indicator] / 100 * population[c, area, year]

Shares come from the JMP estimates (published, or re-estimated with jmp_rules); population is UN WPP
(total) split with the UN WUP urban share, exactly as carried in the JMP files. The output is a long,
tidy table that the unified database can join on (iso3, year, area).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

AREAS = {"u": "urban", "r": "rural", "t": "total"}

# indicator -> (service, JMP variable stem or derivation, is a ladder rung)
INDICATORS: dict[str, tuple[str, str | tuple, bool]] = {
    "water.safely_managed": ("water", "wat_sm", True),
    "water.basic": ("water", ("wat_basal", "-", "wat_sm"), True),
    "water.at_least_basic": ("water", "wat_basal", False),
    "water.limited": ("water", "wat_lim", True),
    "water.unimproved": ("water", "wat_unimp", True),
    "water.surface_water": ("water", "wat_ns", True),
    "water.improved": ("water", ("wat_basal", "+", "wat_lim"), False),
    "water.piped": ("water", "wat_pip", False),
    "water.non_piped_improved": ("water", "wat_imp_npip", False),
    "water.accessible_on_premises": ("water", "wat_imp_prem", False),
    "water.available_when_needed": ("water", "wat_imp_av", False),
    "water.free_from_contamination": ("water", "wat_imp_qual", False),
    "sanitation.safely_managed": ("sanitation", "san_sm", True),
    "sanitation.basic": ("sanitation", ("san_basal", "-", "san_sm"), True),
    "sanitation.at_least_basic": ("sanitation", "san_basal", False),
    "sanitation.limited": ("sanitation", "san_lim", True),
    "sanitation.unimproved": ("sanitation", "san_unimp", True),
    "sanitation.open_defecation": ("sanitation", "san_ns", True),
    "sanitation.sewer_connection": ("sanitation", "san_sew", False),
    "sanitation.septic_tank": ("sanitation", "san_sep", False),
    "sanitation.latrines_and_other": ("sanitation", "san_othimp", False),
    "sanitation.disposed_in_situ": ("sanitation", "san_sdo_sm", False),
    "sanitation.emptied_and_treated": ("sanitation", "san_fst_sm", False),
    "sanitation.wastewater_treated": ("sanitation", "san_sew_sm", False),
    "hygiene.basic": ("hygiene", "hyg_bas", True),
    "hygiene.limited": ("hygiene", "hyg_lim", True),
    "hygiene.no_facility": ("hygiene", "hyg_ns", True),
}


def area_population(estimates: pd.DataFrame) -> pd.DataFrame:
    """Persons by area from pop_t (thousands) and prop_u (% urban): columns pop_u, pop_r, pop_t."""
    total = estimates["pop_t"] * 1000.0
    urban = total * estimates["prop_u"] / 100.0
    return pd.DataFrame({"pop_t": total, "pop_u": urban, "pop_r": total - urban}, index=estimates.index)


def _share(est: pd.DataFrame, spec, area: str) -> pd.Series:
    if isinstance(spec, str):
        col = f"{spec}_{area}"
        return est[col] if col in est else pd.Series(np.nan, index=est.index)
    a, op, b = spec
    a, b = _share(est, a, area), _share(est, b, area)
    return a - b if op == "-" else a + b


def population_served(estimates: pd.DataFrame, *, key: str = "iso3", source: str = "JMP 2025",
                      indicators: dict | None = None) -> pd.DataFrame:
    """Long table: key, year, area, service, indicator, is_rung, pct, area_population, population.

    `estimates` is the wide JMP table (ingest.jmp.read_estimates) or the same schema from re-estimation.
    """
    indicators = indicators or INDICATORS
    pops = area_population(estimates)
    frames = []
    for code, (service, spec, is_rung) in indicators.items():
        for a, area in AREAS.items():
            pct = _share(estimates, spec, a)
            if isinstance(spec, tuple):  # derived rung (e.g. basic = at least basic - safely managed)
                pct = pct.clip(lower=0)
            frames.append(pd.DataFrame({
                key: estimates[key].to_numpy(), "year": estimates["year"].to_numpy(), "area": area,
                "service": service, "indicator": code.split(".", 1)[1], "is_rung": is_rung,
                "pct": pct.to_numpy(), "area_population": pops[f"pop_{a}"].to_numpy(),
            }))
    out = pd.concat(frames, ignore_index=True)
    out["population"] = out["pct"] / 100.0 * out["area_population"]
    out["source"] = source
    return out.dropna(subset=["pct"]).reset_index(drop=True)


def population_served_regions(agg: pd.DataFrame, source: str = "popserved aggregate of JMP 2025") -> pd.DataFrame:
    """Long table for aggregate.aggregate() output: region, year, area, ..., population, source, grouping.

    Region names repeat across groupings (Latin America and the Caribbean is both an SDG and a UNICEF
    region, with different members), so rows are keyed on grouping and region together.
    """
    est = agg.assign(unit=agg["grouping"] + "|" + agg["region"], pop_t=agg["pop_t"] / 1000,
                     prop_u=100 * agg["pop_u"] / agg["pop_t"])
    out = population_served(est, key="unit", source=source)
    grouping, region = out.pop("unit").str.split("|", n=1, expand=True).T.to_numpy()
    out.insert(0, "region", region)
    out["grouping"] = grouping
    return out


def check_ladders(served: pd.DataFrame, tol: float = 0.6) -> pd.DataFrame:
    """Rows where a complete ladder does not sum to 100 % (within `tol` percentage points).

    Water/sanitation ladders without safely managed are checked as at_least_basic + lower rungs.
    """
    key = [c for c in served.columns if c in ("iso3", "region")][0]
    w = served.pivot_table(index=[key, "year", "area", "service"], columns="indicator", values="pct")
    checks = []
    present = set(w.index.get_level_values("service"))
    for svc, top in (("water", ["safely_managed", "basic"]), ("sanitation", ["safely_managed", "basic"])):
        if svc not in present:
            continue
        lower = ["limited", "unimproved", "surface_water" if svc == "water" else "open_defecation"]
        sub = w.xs(svc, level="service").reindex(columns=sorted(set(w.columns) | set(top + lower + ["at_least_basic"])))
        full = sub[top + lower].sum(axis=1, min_count=len(top + lower))
        partial = sub[["at_least_basic"] + lower].sum(axis=1, min_count=1 + len(lower))
        total = full.fillna(partial)
        checks.append(total.rename("ladder_sum").to_frame().assign(service=svc))
    if "hygiene" in present:
        sub = w.xs("hygiene", level="service")
        checks.append(sub[["basic", "limited", "no_facility"]].sum(axis=1, min_count=3).rename("ladder_sum")
                      .to_frame().assign(service="hygiene"))
    res = pd.concat(checks).dropna()
    return res[(res["ladder_sum"] - 100).abs() > tol].reset_index()
