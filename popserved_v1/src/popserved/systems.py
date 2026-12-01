"""System-level population served: utilities, piped schemes, kiosks and water points.

The unified database holds heterogeneous system records. "Population served" is reported for some,
derivable for others (connections, volumes) and must be modelled for the rest. Every estimate here
carries a method code, a low-central-high range and a confidence class so downstream users can filter.

Methods (default priority order; first applicable wins, all candidates are kept):
  reported        reported population served, sanity-checked against other evidence
  connections     residential connections x persons per household x households per connection
                  + public taps x users per tap (capped at the Sphere tap capacity)
  volume          domestic volume delivered / per-capita consumption for the service type
  catchment       point sources: min(capacity, people within the catchment shared between the
                  functional points that cover them)            [spatial.point_catchments]
  service_area    networks: people in the service-area polygon x JMP piped share (area, year)
  technology      default design capacity of the technology (upper-bound flavour, lowest confidence)
Non-functional points are assigned 0 served (their capacity is still reported as `capacity`).

Input: DataFrame with any of the columns listed in SYSTEM_COLUMNS (others pass through).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import vocab

SYSTEM_COLUMNS = {
    "system_id": "unique id",
    "iso3": "country",
    "year": "reference year of the estimate",
    "system_kind": "piped_network | water_point | kiosk | household_supply",
    "source_type": "harmonised JMP source id (water_sources.yaml), e.g. borehole_tubewell",
    "technology": "technology label, e.g. 'Hand Pump - Afridev', 'Motorized Pump', 'Public Tapstand'",
    "functional": "True / False / NaN (unknown)",
    "urban": "True / False",
    "reported_population": "population served as reported by the data provider",
    "residential_connections": "number of active residential (household) connections",
    "households_per_connection": "optional override",
    "public_taps": "number of public taps / standpipes operated by the system",
    "domestic_volume_m3_day": "volume delivered to domestic users (after losses), m3/day",
    "service_area_population": "people living in the service-area polygon (spatial.zone_counts)",
    "catchment_population": "people within the catchment radius (spatial.point_catchments local_pop)",
    "shared_catchment_population": "catchment population shared among functional points (shared_pop)",
}
CONFIDENCE = {"reported": "A_reported", "connections": "B_derived", "volume": "B_derived",
              "catchment": "C_modelled", "service_area": "C_modelled", "technology": "D_default",
              "non_functional": "B_derived"}
DEFAULT_PRIORITY = ["reported", "connections", "volume", "catchment", "service_area", "technology"]


def capacity_class(technology: str | None, source_type: str | None = None, kind: str | None = None) -> str | None:
    """Capacity class (capacity_defaults.yaml) from a technology label, falling back on the source type."""
    classes = vocab.capacity_defaults()["technology_capacity_class"]
    t = vocab.normalise_label(technology or "")
    for key in sorted(classes, key=len, reverse=True):
        if key in t:
            return classes[key]
    by_source = {"public_tap_standpipe": "public_tap", "water_kiosk": "water_kiosk",
                 "unprotected_dug_well": "open_well", "protected_dug_well": "open_well",
                 "protected_spring": "protected_spring", "borehole_tubewell": "handpump"}
    if kind == "kiosk":
        return "water_kiosk"
    return by_source.get(source_type or "")


def _rng(central, low, high):
    return np.asarray(central, float), np.asarray(low, float), np.asarray(high, float)


def estimate_population_served(systems: pd.DataFrame, household_size: pd.DataFrame | dict | None = None,
                               piped_share: pd.DataFrame | None = None,
                               priority: list[str] = DEFAULT_PRIORITY,
                               capacity_cap: bool = True) -> pd.DataFrame:
    """Estimate population served for each system record.

    household_size: DataFrame(iso3, hh_size) from ingest.un.household_size_lookup, or {iso3: size}
    piped_share   : DataFrame(iso3, year, urban(bool), pct) -- JMP piped share for service-area method
    Returns the input with candidate columns pop_<method>[_low|_high], and the selected
    population_served, population_served_low/high, method, confidence, capacity, flags.
    """
    cfg = vocab.capacity_defaults()
    df = systems.copy().reset_index(drop=True)
    n = len(df)
    col = lambda c, default=np.nan: df[c] if c in df else pd.Series(default, index=df.index)  # noqa: E731

    # household size per record
    if isinstance(household_size, pd.DataFrame):
        hh_map = household_size.set_index("iso3")["hh_size"]
    else:
        hh_map = pd.Series(household_size or {}, dtype=float)
    hh = col("iso3").map(hh_map).astype(float)

    # capacity per point from technology / source type
    caps = cfg["capacity_per_point"]
    cls = [capacity_class(t if isinstance(t, str) else None, s if isinstance(s, str) else None,
                          k if isinstance(k, str) else None)
           for t, s, k in zip(col("technology", None), col("source_type", None), col("system_kind", None))]
    df["capacity_class"] = cls
    taps = pd.to_numeric(col("public_taps"), errors="coerce")
    per = lambda key: np.array([caps[c][key] if c in caps else np.nan for c in cls], float)  # noqa: E731
    mult = np.where(np.array(cls, dtype=object) == "public_tap", taps.fillna(1).clip(lower=1), 1.0)
    df["capacity"], df["capacity_low"], df["capacity_high"] = per("central") * mult, per("low") * mult, per("high") * mult

    cand: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    rep = pd.to_numeric(col("reported_population"), errors="coerce").where(lambda s: s > 0)
    cand["reported"] = _rng(rep, rep, rep)

    hpc = cfg["households_per_connection"]
    conn = pd.to_numeric(col("residential_connections"), errors="coerce")
    hpc_c = pd.to_numeric(col("households_per_connection"), errors="coerce").fillna(hpc["central"])
    tap_users = taps * caps["public_tap"]["central"]
    has_conn = conn.notna() | taps.notna()
    c_central = (conn.fillna(0) * hh * hpc_c + tap_users.fillna(0)).where(has_conn)
    c_low = (conn.fillna(0) * hh * 0.9 * hpc["low"] + (taps * caps["public_tap"]["low"] * 0.5).fillna(0)).where(has_conn)
    c_high = (conn.fillna(0) * hh * 1.1 * hpc["high"] + (taps * caps["public_tap"]["high"]).fillna(0)).where(has_conn)
    cand["connections"] = _rng(c_central, c_low, c_high)

    lpcd = cfg["per_capita_consumption_lpcd"]
    kind = col("system_kind", "").fillna("")
    lp_key = np.where(kind.eq("piped_network"), "household_connection",
                      np.where(np.array(cls, dtype=object) == "motorized_pump", "mechanized_point_source", "standpipe"))
    vol = pd.to_numeric(col("domestic_volume_m3_day"), errors="coerce") * 1000
    lp = lambda key: np.array([lpcd[k][key] for k in lp_key], float)  # noqa: E731
    cand["volume"] = _rng(vol / lp("central"), vol / lp("high"), vol / lp("low"))

    shared = pd.to_numeric(col("shared_catchment_population"), errors="coerce")
    local = pd.to_numeric(col("catchment_population"), errors="coerce")
    is_point = ~kind.eq("piped_network")
    if not capacity_cap:  # sensitivity: catchment demand alone decides
        cat_c = cat_l = shared.where(is_point & shared.notna())
        cat_h = local.fillna(shared).where(is_point & shared.notna())
    else:
        cat_c = np.fmin(shared, df["capacity"]).where(is_point & shared.notna())
        cat_l = np.fmin(shared, df["capacity_low"]).where(is_point & shared.notna())
        cat_h = np.fmin(local.fillna(shared), df["capacity_high"]).where(is_point & shared.notna())
    cand["catchment"] = _rng(cat_c, cat_l, cat_h)

    sa = pd.to_numeric(col("service_area_population"), errors="coerce")
    if piped_share is not None and "iso3" in df:
        key = piped_share.set_index(["iso3", "year", "urban"])["pct"]
        idx = list(zip(col("iso3"), col("year"), col("urban", False).fillna(False).astype(bool)))
        ps = pd.Series([key.get(i, np.nan) for i in idx], index=df.index) / 100
    else:
        ps = pd.Series(np.nan, index=df.index)
    sa_c = (sa * ps).where(kind.eq("piped_network"))
    cand["service_area"] = _rng(sa_c, sa_c * 0.75, np.fmin(sa_c * 1.25, sa))

    cand["technology"] = _rng(df["capacity"].where(is_point), df["capacity_low"].where(is_point),
                              df["capacity_high"].where(is_point))

    for m, (c, lo, hi) in cand.items():
        df[f"pop_{m}"], df[f"pop_{m}_low"], df[f"pop_{m}_high"] = c, lo, hi

    out_c, out_l, out_h = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    method = np.full(n, None, dtype=object)
    for m in priority:
        c, lo, hi = cand[m]
        take = np.isnan(out_c) & ~np.isnan(c)
        out_c[take], out_l[take], out_h[take], method[take] = c[take], lo[take], hi[take], m
    func = col("functional")
    nonf = func.eq(False).to_numpy()
    out_c[nonf], out_l[nonf], out_h[nonf], method[nonf] = 0, 0, 0, "non_functional"
    df["population_served"], df["population_served_low"], df["population_served_high"] = out_c, out_l, out_h
    df["method"] = method
    df["confidence"] = [CONFIDENCE.get(m) if m else None for m in method]

    # triangulation flags
    flags = [[] for _ in range(n)]
    other = np.fmax(np.nan_to_num(cand["connections"][0], nan=-1), np.nan_to_num(cand["volume"][0], nan=-1))
    other = np.where(other < 0, np.nan, other)
    ratio = cand["reported"][0] / other
    for i in np.where((ratio > 2) | (ratio < 0.5))[0]:
        flags[i].append("reported_vs_derived_factor_gt_2")
    over = cand["reported"][0] > np.where(np.isnan(sa), np.inf, sa * 1.05)
    for i in np.where(over)[0]:
        flags[i].append("reported_exceeds_service_area_population")
    over_cap = (cand["reported"][0] > df["capacity_high"].to_numpy() * 3) & is_point.to_numpy()
    for i in np.where(over_cap)[0]:
        flags[i].append("reported_exceeds_3x_capacity")
    for i in np.where(func.isna().to_numpy())[0]:
        flags[i].append("functionality_unknown")
    df["flags"] = [";".join(f) for f in flags]
    return df


def reconcile(estimates: pd.DataFrame, control: pd.DataFrame, by=("iso3", "year", "urban", "supply")) -> pd.DataFrame:
    """Compare bottom-up sums with top-down JMP control totals.

    estimates: output of estimate_population_served with a 'supply' column ('piped' | 'non_piped_improved'
               | 'unimproved' | 'surface_water') and 'urban'.
    control  : DataFrame with the same keys and 'population' (served.population_served subset).
    Returns sums, the control total and the ratio bottom_up / control (inventory completeness or
    over-counting signal: < 1 means systems are missing from the inventory; > 1 means double counting
    or inflated reported figures).
    """
    by = [b for b in by if b in estimates.columns and b in control.columns]
    bu = estimates.groupby(by).agg(n_systems=("population_served", "size"),
                                   bottom_up=("population_served", "sum"),
                                   bottom_up_low=("population_served_low", "sum"),
                                   bottom_up_high=("population_served_high", "sum")).reset_index()
    out = bu.merge(control[by + ["population"]].rename(columns={"population": "control"}), on=by, how="outer")
    out["ratio"] = out["bottom_up"] / out["control"]
    return out
