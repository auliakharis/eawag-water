"""Population estimates for every feature of a water-feature table (the team's OSM drinking-water file).

For every feature (one country at a time, WorldPop 100 m rescaled to the UN WPP total):

  pop_within_1km          people living within 1 km (all features)
  population_served       people estimated to use it, with _low/_high, method and confidence:

    access points (taps, wells, springs, fountains, ...)
        min(capacity, dependent people within 1 km shared between the active access points covering them)
        "dependent" = the share of the local population (ADM2 ladder, urban or rural, from the downscaling)
        that uses this class of source, so a tap in a city where everyone has piped water at home gets few:
            piped public point     improved x off-premises fraction (national, same area)
            non-piped improved     improved x non-piped fraction (national, same area)
            unimproved             unimproved
            surface water          surface water
            undetermined           improved x off-premises fraction + unimproved
        capacity = design users per point (capacity_defaults.yaml: 250 per tap, 300-500 per handpump, ...)
    network assets (storage tanks, water towers, covered reservoirs, water works, spring boxes)
        people within 2 km shared between the assets covering them x piped share (proxy, confidence D)
    open reservoirs
        not estimated: raw-water bodies, many for irrigation or hydropower
    duplicates / excluded rows of the input
        not estimated (pointer to the primary feature / the input's exclusion reason)
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from . import paths, spatial, systems

NETWORK = {"storage_tank", "water_tower", "reservoir_covered", "water_works", "spring_box"}
WATER_BODY = {"reservoir"}
TAP_LIKE = {"water_tap", "drinking_water_point", "fountain", "water_point", "other_with_drinking_water"}
ACCESS_RADIUS_M, NETWORK_RADIUS_M = 1000.0, 2000.0


@lru_cache(maxsize=1)
def _crosswalk() -> pd.DataFrame:
    cw = pd.read_csv(paths.REFERENCE / "source_crosswalk.csv")
    return cw[(cw["dataset"] == "osm") & (cw["dimension"] == "source_type")].set_index("value")


def source_class(feature_type: pd.Series, jmp_source: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(dependence class, harmonised source type) of each access point."""
    cw = _crosswalk()
    harmonised = jmp_source.map(cw["harmonised_id"])
    jclass = jmp_source.map(cw["jmp_class"])
    piped = jmp_source.map(cw["piped"]).eq(True)
    cls = np.select(
        [piped | (jclass.isin(["undetermined", np.nan]) & feature_type.isin(TAP_LIKE)),
         jclass.eq("improved"), jclass.eq("unimproved"), jclass.eq("surface_water")],
        ["piped_public", "non_piped_improved", "unimproved", "surface_water"], default="undetermined")
    return pd.Series(cls, index=feature_type.index), harmonised


def technology_label(feature_type: pd.Series, harmonised: pd.Series) -> pd.Series:
    """Label that systems.capacity_class maps to a capacity class."""
    out = pd.Series(None, index=feature_type.index, dtype=object)
    out[feature_type.isin(TAP_LIKE)] = "public tap"
    out[feature_type.eq("spring")] = "spring"
    well = feature_type.eq("water_well")
    out[well] = "hand pump"
    out[well & harmonised.isin(["protected_dug_well", "unprotected_dug_well"])] = "open well"
    out[harmonised.isin(["public_tap_standpipe", "piped_other"])] = "public tap"
    out[harmonised.isin(["tanker_truck", "cart_small_tank"]) | feature_type.eq("delivered")] = "kiosk"
    return out


@lru_cache(maxsize=1)
def _national() -> pd.DataFrame:
    """Country x area water indicators (%), latest year <= 2024, wide."""
    nat = pd.read_parquet(paths.PROCESSED / "population_served_country.parquet",
                          columns=["iso3", "year", "area", "service", "indicator", "pct"])
    nat = nat[(nat["service"] == "water") & (nat["year"] <= 2024)]
    w = nat.pivot_table(index=["iso3", "year", "area"], columns="indicator", values="pct").reset_index()
    w = w.sort_values("year").groupby(["iso3", "area"]).tail(1)
    w["f_off"] = (w["improved"] - w["accessible_on_premises"]) / w["improved"]
    w["f_npip"] = w["non_piped_improved"] / w["improved"]
    for f in ("f_off", "f_npip"):
        w[f] = w[f].clip(0, 1)
    return w


@lru_cache(maxsize=1)
def _regional_fractions() -> pd.DataFrame:
    """SDG-region medians of the off-premises / non-piped fractions, for countries without them."""
    from .ingest import jmp
    from . import sources

    reg = jmp.read_estimates(sources.jmp_file("WLD")).drop_duplicates("iso3").set_index("iso3")["region_sdg"]
    w = _national().assign(region=lambda d: d["iso3"].map(reg))
    return w.groupby(["region", "area"])[["f_off", "f_npip"]].median()


def national_context(iso3: str) -> dict:
    """{area: {improved, unimproved, surface_water, piped, f_off, f_npip, fallback}} for urban and rural."""
    from .ingest import jmp
    from . import sources

    w = _national()
    w = w[w["iso3"] == iso3].set_index("area")
    region = jmp.read_estimates(sources.jmp_file("WLD")).drop_duplicates("iso3").set_index("iso3")["region_sdg"].get(iso3)
    reg = _regional_fractions()
    out = {}
    for area in ("urban", "rural"):
        src = area if area in w.index and pd.notna(w.loc[area].get("improved")) else "total"
        r = w.loc[src] if src in w.index else pd.Series(dtype=float)
        d = {k: float(r.get(k, np.nan)) for k in ("improved", "unimproved", "surface_water", "piped", "f_off", "f_npip")}
        fb = []
        for f in ("f_off", "f_npip"):
            if np.isnan(d[f]) and (region, area) in reg.index:
                d[f] = float(reg.loc[(region, area), f])
                fb.append(f"{f}_sdg_region_median")
        d["fallback"] = ";".join(fb + ([f"{area}_from_total"] if src == "total" and not r.empty else []))
        out[area] = d
    return out


def unit_ladders(rows: pd.DataFrame | None) -> dict:
    """(unit_id, urban) -> {improved, unimproved, surface_water} from the downscaled water rows."""
    if rows is None or rows.empty:
        return {}
    w = rows[(rows["service"] == "water") & rows["area"].isin(["urban", "rural"])]
    if w.empty:  # e.g. GRD: no JMP water ladder, so no unit ladders -> national figures are used
        return {}
    w = w.pivot_table(index=["unit_id", "area"], columns="indicator", values="pct")
    w = w.reindex(columns=sorted(set(w.columns) | {"at_least_basic", "limited", "unimproved", "surface_water"}))
    improved = w["at_least_basic"].fillna(0) + w["limited"].fillna(0)
    out = {}
    for (uid, area), imp, unimp, surf in zip(w.index, improved, w["unimproved"], w["surface_water"]):
        out[(uid, area == "urban")] = {"improved": imp, "unimproved": unimp, "surface_water": surf}
    return out


def estimate(features: pd.DataFrame, grid: spatial.PopulationGrid, scale: float, urban_blocks: np.ndarray,
             block_transform, iso3: str, year: int, adm: dict | None = None,
             rows: pd.DataFrame | None = None, access_radius_m: float = ACCESS_RADIUS_M,
             capacity_cap: bool = True) -> pd.DataFrame:
    """Per-feature table for one country (columns described in the module docstring).

    features needs feature_id, lon, lat, feature_type, layer, kept, included, availability, jmp_source,
    reason, duplicate_of. adm: reporting layers as in subnational.run_country; rows: its long table.
    access_radius_m / capacity_cap: sensitivity switches (column names keep the 1 km / 2 km defaults).
    """
    from .subnational import assign_points

    f = features.reset_index(drop=True)
    lon, lat = f["lon"].to_numpy(float), f["lat"].to_numpy(float)
    out = f[["feature_id"]].copy()
    out["iso3"] = iso3
    for level, layer in (adm or {}).items():
        out[f"{level}_unit_id"] = assign_points(lon, lat, layer)
    # urban/rural of the ~1 km block holding each feature (the same mask as the downscaling)
    bt = block_transform
    bc = np.floor((lon - bt.c) / bt.a).astype(int)
    br = np.floor((lat - bt.f) / bt.e).astype(int)
    inside = (br >= 0) & (br < urban_blocks.shape[0]) & (bc >= 0) & (bc < urban_blocks.shape[1])
    urban = np.zeros(len(f), bool)
    urban[inside] = urban_blocks[br[inside], bc[inside]]
    out["urban"] = urban
    g = grid.transform
    in_raster = ((lon >= g.c) & (lon <= g.c + g.a * grid.width) & (lat <= g.f) & (lat >= g.f + g.e * grid.height))

    primary = f["kept"].astype(bool) & f["included"].astype(bool)
    access = primary & f["layer"].eq("access_point")
    network = primary & f["feature_type"].isin(NETWORK)
    functional = f["availability"].map({"functional": True, "seasonal": True, "non_functional": False})
    active = access & ~functional.eq(False)

    c1 = grid.point_catchments(lon, lat, access_radius_m, active=active.to_numpy())
    out["pop_within_1km"] = c1["local_pop"].to_numpy() * scale
    out["n_active_points_within_2km"] = c1["n_neighbours"].to_numpy()

    # dependent share of the local population, by source class, from the unit ladder (ADM2 > ADM1 > country)
    nat = national_context(iso3)
    ladders = unit_ladders(rows)
    cls, harmonised = source_class(f["feature_type"], f["jmp_source"])
    dep = np.full(len(f), np.nan)
    basis = np.full(len(f), "country", dtype=object)
    for i in np.flatnonzero(access.to_numpy()):
        area = "urban" if urban[i] else "rural"
        lad, b = None, "country"
        for level in ("adm2", "adm1"):
            uid = out.at[i, f"{level}_unit_id"] if f"{level}_unit_id" in out else None
            if uid is not None and (uid, urban[i]) in ladders:
                lad, b = ladders[(uid, urban[i])], level
                break
        n = nat[area]
        lad = lad or {k: n[k] for k in ("improved", "unimproved", "surface_water")}
        c = cls.iat[i]
        if c == "piped_public":
            v = lad["improved"] * n["f_off"]
        elif c == "non_piped_improved":
            v = lad["improved"] * n["f_npip"]
        elif c in ("unimproved", "surface_water"):
            v = lad[c]
        else:
            v = lad["improved"] * n["f_off"] + lad["unimproved"]
        dep[i], basis[i] = v / 100, b
    out["source_class"] = np.where(access, cls, None)
    out["dependent_share"] = dep
    out["dependent_share_basis"] = np.where(access, basis, None)

    est = systems.estimate_population_served(
        pd.DataFrame({"iso3": iso3, "year": year, "system_kind": "water_point", "source_type": harmonised,
                      "technology": technology_label(f["feature_type"], harmonised), "functional": functional,
                      "catchment_population": out["pop_within_1km"] * dep,
                      "shared_catchment_population": c1["shared_pop"].to_numpy() * scale * dep}),
        priority=["catchment"], capacity_cap=capacity_cap)
    a = access.to_numpy()
    for col in ("population_served", "population_served_low", "population_served_high"):
        out[col] = np.where(a, est[col], np.nan)
    out["method"] = np.where(a, est["method"], None)
    out["confidence"] = np.where(a, est["confidence"], None)
    out["capacity"] = np.where(a, est["capacity"], np.nan)
    flags = np.where(a, est["flags"], "")
    fb = ";".join(x for x in (nat["urban"]["fallback"], nat["rural"]["fallback"]) if x)
    if fb:
        flags = np.where(a, np.char.add(flags.astype(str), ";" + fb), flags)
    flags = np.where(in_raster, flags, np.char.add(np.asarray(flags, dtype=str), ";outside_country_population_raster"))
    out["estimate_flags"] = pd.Series(flags).str.strip(";").replace("", None)

    # network assets: piped population nearby, shared between assets (proxy)
    if network.any():
        idx = np.flatnonzero(network.to_numpy())
        c2 = grid.point_catchments(lon[idx], lat[idx], NETWORK_RADIUS_M)
        piped = np.array([nat["urban" if urban[i] else "rural"]["piped"] for i in idx]) / 100
        out.loc[idx, "population_served"] = c2["shared_pop"].to_numpy() * scale * piped
        out.loc[idx, "population_served_low"] = out.loc[idx, "population_served"] * 0.5
        out.loc[idx, "population_served_high"] = c2["local_pop"].to_numpy() * scale * piped
        out.loc[idx, "method"] = "network_proxy_2km_piped"
        out.loc[idx, "confidence"] = "D_proxy"

    kind = np.select([~f["kept"].astype(bool) & f["included"].astype(bool), ~f["included"].astype(bool),
                      f["feature_type"].isin(WATER_BODY), network, access],
                     ["duplicate", "excluded", "water_body", "network_asset", "access_point"], default="other")
    out.insert(1, "estimate_kind", kind)
    note = pd.Series(None, index=out.index, dtype=object)
    note[kind == "duplicate"] = "duplicate of " + f["duplicate_of"].astype(str)
    note[kind == "excluded"] = "excluded in input: " + f["reason"].astype(str)
    note[kind == "water_body"] = "open reservoir: raw-water body, served population not estimated"
    out["note"] = note
    return out


ALGORITHM = "popserved.feature_estimates v1.0"
CLASS_TEXT = {
    "piped_public": "off-premises improved water (public taps, standpipes)",
    "non_piped_improved": "non-piped improved sources (boreholes, protected wells and springs)",
    "unimproved": "unimproved sources (unprotected wells and springs)",
    "surface_water": "surface water",
    "undetermined": "off-premises improved or unimproved sources",
}


def describe(est: pd.DataFrame, country_inputs: dict[str, str] | None = None) -> pd.DataFrame:
    """Provenance columns for an estimate() table: algorithm, limited_by, inputs, explanation.

    limited_by says what decided the number: capacity_cap | catchment_demand | no_dependent_population |
    no_jmp_estimate | no_people_nearby | non_functional | network_proxy | not_estimated_<kind>. country_inputs maps
    ISO3 -> data sources used for that country (WorldPop, JMP, boundaries, DHS survey).
    """
    e = est
    kind, served, cap = e["estimate_kind"], e["population_served"], e["capacity"]
    dep, pop = e["dependent_share"], e["pop_within_1km"]
    acc = kind.eq("access_point")
    limited = np.select(
        [acc & e["method"].eq("non_functional"), acc & pop.le(0), acc & dep.isna(), acc & dep.le(0),
         acc & cap.notna() & (served >= cap - 1e-6), acc, kind.eq("network_asset")],
        ["non_functional", "no_people_nearby", "no_jmp_estimate", "no_dependent_population", "capacity_cap",
         "catchment_demand",
         "network_proxy"], default="not_estimated_" + kind.astype(str))
    text = []
    for k, lim, s, lo, hi, c, d, p, n, cls, basis, note in zip(
            kind, limited, served, e["population_served_low"], e["population_served_high"], cap, dep, pop,
            e["n_active_points_within_2km"], e["source_class"], e["dependent_share_basis"], e["note"]):
        near = f"{p:,.0f} people live within 1 km" if pd.notna(p) else "population nearby not computed"
        what = CLASS_TEXT.get(cls, "")
        rng = f" (range {lo:,.0f}-{hi:,.0f})" if pd.notna(lo) and pd.notna(hi) and round(lo) != round(hi) else ""
        others = (f"shared with the {n} other active points within 2 km" if n else "no other active point within 2 km")
        if lim == "capacity_cap":
            t = (f"{s:,.0f} users{rng}: capped at the design capacity of this point type ({c:,.0f}). "
                 f"{d:.0%} of the {p:,.0f} people within 1 km rely on {what} ({basis} ladder); {others}.")
        elif lim == "catchment_demand":
            t = (f"{s:,.0f} users{rng}: {d:.0%} of the {p:,.0f} people within 1 km rely on {what} "
                 f"({basis} ladder); {others}; below the capacity of {c:,.0f}.")
        elif lim == "no_dependent_population":
            t = f"0 users: almost no one here relies on {what} (JMP, {basis} ladder); {near}."
        elif lim == "no_jmp_estimate":
            t = f"Not estimated: JMP has no water estimates for this country; {near}."
        elif lim == "no_people_nearby":
            t = "0 users: no one lives within 1 km according to WorldPop."
        elif lim == "non_functional":
            t = f"0 users: reported non-functional in the input; {near}."
        elif lim == "network_proxy":
            t = (f"About {s:,.0f} people{rng}, low confidence: people within 2 km using piped "
                 f"water (JMP share), shared among the network assets nearby. {near}.")
        else:
            t = f"Not estimated: {note}. {near}."
        text.append(t)
    inputs = e["iso3"].map(country_inputs or {})
    return pd.DataFrame({"algorithm": ALGORITHM, "limited_by": limited, "inputs": inputs, "explanation": text},
                        index=e.index)
