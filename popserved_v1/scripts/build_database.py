"""Package the population-served component of the unified water database.

    .venv/bin/python scripts/build_database.py --resolution 1km      # after scripts/global_subnational.py

Writes deliverables/population_served/:

  population_served.parquet         fact table: world, regions, countries (2000-2024), ADM1/ADM2 (one year)
  geo_units.parquet                 GeoParquet: every unit_id of the fact table (ADM geometry, simplified)
  osm_points_admin_units.parquet    OSM access point feature_id -> ADM1/ADM2 unit (+ catchment people at 100 m)
  source_crosswalk.csv              OSM / WPdx / mWater values -> harmonised ids (+ record counts)
  indicator_definitions.csv         JMP ladders: rungs, cumulative indicators, components
  subnational_diagnostics.csv       per-country method, DHS survey, checks
  kenya_v2/                         Kenya OSM-covariate approach (docs/osm_approach.md), packed as is
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import shapely
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import feature_estimates, paths, sources  # noqa: E402
from popserved.ingest import jmp, un  # noqa: E402

OUT = paths.REPO_ROOT / "deliverables" / "population_served"  # --resolution 100m writes population_served_100m
FACT_COLS = ["unit_id", "geo_level", "iso3", "year", "area", "service", "indicator", "is_rung", "pct",
             "population", "area_population", "method", "pattern_survey", "source"]
RUNG_COUNT = {"water": (4, 5), "sanitation": (4, 5), "hygiene": (3,)}  # complete ladder sizes


def fix_rungs(df: pd.DataFrame) -> pd.DataFrame:
    """Make is_rung exhaustive: where safely managed is not estimated, at_least_basic is the top rung,
    so rung shares of every unit/year/area/service sum to 100 %."""
    key = ["unit_id", "year", "area", "service"]
    has_sm = df[df["indicator"].eq("safely_managed")].drop_duplicates(key)[key].assign(_sm=True)
    df = df.merge(has_sm, on=key, how="left")
    top = df["indicator"].eq("at_least_basic") & df["_sm"].isna() & df["service"].isin(["water", "sanitation"])
    df.loc[top, "is_rung"] = True
    # JMP publishes some ladders only in part (mostly hygiene; regions below the coverage threshold)
    r = df[df["is_rung"]].groupby(key)["pct"].agg(["sum", "count"]).reset_index()
    r["ladder_complete"] = [(n in RUNG_COUNT[sv]) and abs(t - 100) <= 1
                            for sv, n, t in zip(r["service"], r["count"], r["sum"])]
    df = df.merge(r[key + ["ladder_complete"]], on=key, how="left")
    df["ladder_complete"] = df["ladder_complete"].fillna(False).astype(bool)
    return df.drop(columns="_sm")


def fact_table(resolution: str) -> pd.DataFrame:
    nat = pd.read_parquet(paths.PROCESSED / "population_served_country.parquet")
    nat = nat.assign(unit_id=nat["iso3"], geo_level="country", method="jmp_published", pattern_survey=None)
    reg = pd.read_parquet(paths.PROCESSED / "population_served_regions.parquet")
    world = reg["grouping"].eq("world")
    reg = reg.assign(unit_id=np.where(world, "WORLD", reg["grouping"] + ":" + reg["region"]),
                     geo_level=np.where(world, "world", "region"), iso3=None, method="jmp_method_aggregate",
                     pattern_survey=None)
    reg = reg.drop_duplicates(["unit_id", "year", "area", "service", "indicator"])
    sub = pd.read_parquet(paths.PROCESSED / "global" / resolution / "population_served_subnational.parquet")
    src = f"JMP 2025; UN WPP 2024; WorldPop R2025A {resolution}; geoBoundaries gbOpen"
    sub = sub.assign(method="downscaled_" + sub["method"],
                     source=np.where(sub["pattern_survey"].notna(), src + "; DHS " + sub["pattern_survey"].fillna(""), src))
    df = pd.concat([fix_rungs(x[FACT_COLS]) for x in (reg, nat, sub)], ignore_index=True)
    df = df[FACT_COLS[:8] + ["ladder_complete"] + FACT_COLS[8:]]
    for c in ("geo_level", "area", "service", "indicator", "method", "source", "iso3", "pattern_survey"):
        df[c] = df[c].astype("category")
    df["year"] = df["year"].astype("int16")
    return df


def geo_units(resolution: str) -> pd.DataFrame:
    w = jmp.read_estimates(sources.jmp_file("WLD"))
    latest = w.sort_values("year").groupby("iso3").tail(1)  # a few JMP series end before 2024 (ERI, COG, ...)
    m49 = un.read_m49()
    c = latest[["iso3", "name", "region_sdg", "region_who", "region_unicef_programme", "region_income", "pop_t", "year"]]
    c = c.rename(columns={"year": "population_year"})
    c = c.merge(m49[["iso3", "iso2", "m49_code", "m49_region", "m49_subregion"]], on="iso3", how="left")
    c.loc[c["iso3"].eq("XKX"), "iso2"] = "XK"
    countries = c.rename(columns={"region_sdg": "sdg_region", "region_who": "who_region",
                                  "region_unicef_programme": "unicef_region", "region_income": "income_group"})
    countries = countries.assign(unit_id=countries["iso3"], geo_level="country", parent_unit_id="WORLD",
                                 population=countries.pop("pop_t") * 1000)
    reg = pd.read_parquet(paths.PROCESSED / "population_served_regions.parquet", columns=["grouping", "region"])
    reg = reg.drop_duplicates()
    regions = pd.DataFrame({"unit_id": np.where(reg["grouping"].eq("world"), "WORLD", reg["grouping"] + ":" + reg["region"]),
                            "geo_level": np.where(reg["grouping"].eq("world"), "world", "region"),
                            "name": reg["region"], "grouping": reg["grouping"]}).drop_duplicates("unit_id")
    adm = pd.read_parquet(paths.PROCESSED / "global" / resolution / "admin_units.parquet")
    # ~200 m tolerance keeps the published file small; the run itself used the geoBoundaries geometry
    geom = shapely.simplify(shapely.from_wkb(adm["geometry"].to_numpy()), 0.002, preserve_topology=True)
    adm = adm.assign(geometry=shapely.to_wkb(geom), population_year=int(
        pd.read_csv(paths.PROCESSED / "global" / resolution / "diagnostics.csv")["year"].max()))
    adm = adm.merge(countries[["iso3", "iso2"]], on="iso3", how="left")
    out = pd.concat([regions, countries, adm], ignore_index=True)
    first = ["unit_id", "geo_level", "name", "iso3", "iso2", "parent_unit_id", "population"]
    return out[first + [c for c in out.columns if c not in first and c != "geometry"] + ["geometry"]]


def country_inputs(g: Path, resolution: str) -> dict[str, str]:
    """ISO3 -> data sources behind its feature estimates (from the run diagnostics)."""
    d = pd.read_csv(g / "diagnostics.csv")
    out = {}
    for r in d.itertuples():
        fb = getattr(r, "raster_fallback_source", None)
        parts = [f"{fb} to UN WPP 2024" if isinstance(fb, str) else
                 f"WorldPop R2025A {resolution} 2024 (rescaled to UN WPP 2024)", "JMP 2025 water ladders"]
        if getattr(r, "status", "") == "ok":
            parts.append("geoBoundaries gbOpen ADM1/ADM2 ladders")
            survey = getattr(r, "pattern_survey", None)
            parts.append(f"DHS {survey} regional pattern" if isinstance(survey, str) else "urban/rural pattern only")
        else:
            parts.append("national ladder only (no sub-national units)")
        parts.append("capacities: Sphere 2018, WHO 2025 compendium")
        out[r.iso3] = "; ".join(parts)
    return out


def feature_coverage(pts: pd.DataFrame) -> pd.DataFrame:
    """Per country: people served by mapped access points vs the JMP population collecting water off
    premises (improved off premises + unimproved + surface water). A ratio well below 1 means the map
    misses most water points; above 1 means overlapping or over-estimated points."""
    from popserved import feature_estimates

    acc = pts[pts["estimate_kind"].eq("access_point")]
    by = acc.groupby("iso3").agg(n_access_points=("feature_id", "size"), served=("population_served", "sum"),
                                 served_low=("population_served_low", "sum"),
                                 served_high=("population_served_high", "sum")).reset_index()
    nat = pd.read_parquet(paths.PROCESSED / "population_served_country.parquet")
    nat = nat[(nat["service"] == "water") & nat["area"].isin(["urban", "rural"]) & (nat["year"] <= 2024)]
    rows = []
    for iso3 in by["iso3"]:
        try:
            ctx = feature_estimates.national_context(iso3)
        except Exception:  # noqa: BLE001
            continue
        n = nat[nat["iso3"] == iso3]
        if n.empty:
            continue
        n = n[n["year"] == n["year"].max()].pivot_table(index="area", columns="indicator", values="area_population", aggfunc="first")
        total = 0.0
        for area in ("urban", "rural"):
            if area not in n.index:
                continue
            c = ctx[area]
            share = (c["improved"] * c["f_off"] + c["unimproved"] + c["surface_water"]) / 100
            total += float(n.loc[area].iloc[0]) * share if not np.isnan(share) else 0.0
        rows.append({"iso3": iso3, "jmp_people_collecting_off_premises": total})
    out = by.merge(pd.DataFrame(rows), on="iso3", how="left")
    out["ratio_served_to_jmp"] = out["served"] / out["jmp_people_collecting_off_premises"].where(lambda x: x > 0)
    return out


# which OSM features each capacity class applies to (feature_estimates.technology_label -> systems.capacity_class)
CAPACITY_APPLIES_TO = {
    "public_tap": "water_tap, drinking_water_point, fountain, water_point, other_with_drinking_water; "
                  "any feature whose jmp_source is public_tap or piped",
    "handpump": "water_well with jmp_source borehole or undetermined",
    "open_well": "water_well with jmp_source protected_well or unprotected_well",
    "protected_spring": "spring",
    "water_kiosk": "not used for point features (delivered water takes the public_tap cap)",
    "manual_suction_pump": "not used for OSM features (no pump type in the input)",
    "motorized_pump": "not used for OSM features (no pump type in the input)",
}


CITATIONS = {
    "[SPH]": "Sphere Association (2018) The Sphere Handbook, Water supply standard 2.1",
    "[WC]": "WHO (2025) Compendium of drinking-water systems and technologies from source to consumer",
    "[WPDX]": "Water Point Data Exchange, WPdx+",
}


def _cite(text: str) -> str:
    """'[SPH] 250 people per tap' -> 'Sphere ... standard 2.1: 250 people per tap'."""
    for tag, full in CITATIONS.items():
        if text.strip() == tag:
            return full
        text = text.replace(f"{tag} ", f"{full}: ")
    return " ".join(text.split())


def capacity_parameters() -> pd.DataFrame:
    """The users-per-point caps of the per-feature estimates, with sources (from capacity_defaults.yaml)."""
    cfg = yaml.safe_load((paths.REFERENCE / "capacity_defaults.yaml").read_text())
    rows = []
    for cls, v in cfg["capacity_per_point"].items():
        basis = v.get("basis", "published")
        rows.append({"capacity_class": cls, "users_central": v["central"], "users_low": v["low"],
                     "users_high": v["high"], "unit": v.get("unit", "per point"),
                     "applies_to_osm_features": CAPACITY_APPLIES_TO.get(cls, ""),
                     "basis": "assumption" if str(basis).startswith("assumption") else basis,
                     "basis_detail": basis, "sources": " | ".join(_cite(x) for x in v.get("sources", []))})
    out = pd.DataFrame(rows)
    out["note"] = ("Sphere (2018) figures are humanitarian maximums (about 8 h/day access, >= 15 L/person/day), "
                   "not national design norms. Population served = min(cap, dependent people in the 1 km "
                   "catchment); the cap binds only where local demand exceeds it (limited_by = capacity_cap).")
    return out


def indicator_definitions() -> pd.DataFrame:
    lad = yaml.safe_load((paths.REFERENCE / "service_ladders.yaml").read_text())
    rows = []
    for service, spec in lad.items():
        for i, r in enumerate(spec.get("rungs", []), 1):
            rows.append({"service": service, "indicator": r["id"], "kind": "rung", "rung_order": i,
                         "label": r.get("label"), "jmp_var": r.get("jmp_var"),
                         "definition": " ".join(str(r.get("definition", "")).split())})
        for k, v in (spec.get("cumulative") or {}).items():
            rows.append({"service": service, "indicator": k, "kind": "cumulative", "jmp_var": v.get("jmp_var"),
                         "label": k.replace("_", " ").capitalize(),
                         "definition": "Sum of rungs: " + ", ".join(v.get("rungs", []))})
        for k, v in (spec.get("components") or {}).items():
            rows.append({"service": service, "indicator": k, "kind": "component", "jmp_var": v.get("jmp_var"),
                         "label": k.replace("_", " ").capitalize(),
                         "definition": " ".join(str(v.get("definition", "")).split())})
    return pd.DataFrame(rows)


def crosswalk_with_counts(osm_path: Path | None) -> pd.DataFrame:
    cw = pd.read_csv(paths.REFERENCE / "source_crosswalk.csv")
    counts = {}
    if osm_path and osm_path.exists():
        for field in ("jmp_source", "availability"):
            vc = pd.read_parquet(osm_path, columns=[field])[field].value_counts()
            counts.update({("osm", field, k): int(v) for k, v in vc.items()})
    cache = paths.RAW / "wpdx" / "basic_value_counts.json"
    if not cache.exists():
        res = {}
        for field in ("water_source_clean", "water_tech_clean", "status_clean", "management_clean"):
            try:
                r = requests.get(f"{sources.WPDX_PLUS_URL.replace('eqje-vguj', 'jfkt-jmqa')}?$select={field},count(*) as n"
                                 f"&$group={field}&$limit=500", timeout=120).json()
                res[field] = {str(x.get(field)): int(x["n"]) for x in r}
            except (requests.RequestException, ValueError, KeyError):
                pass
        cache.write_text(json.dumps(res, indent=1))
    for field, vc in json.loads(cache.read_text()).items():
        counts.update({("wpdx", field, k): v for k, v in vc.items()})
    cw.insert(4, "n_records", [counts.get((d, f, v)) for d, f, v in zip(cw["dataset"], cw["field"], cw["value"])])
    cw["n_records"] = cw["n_records"].astype("Int64")
    return cw


def pack_kenya_v2(dest: Path) -> list[str]:
    files = {
        "water_ladder_adm1_2024.csv": paths.PROCESSED / "v2" / "KEN" / "osm" / "water_ladder_adm1_2024.csv",
        "water_ladder_adm2_2024.csv": paths.PROCESSED / "v2" / "KEN" / "osm" / "water_ladder_adm2_2024.csv",
        "water_ladder_1km_2024.tif": paths.PROCESSED / "v2" / "KEN" / "osm" / "water_ladder_1km_2024.tif",
        "water_points_2024.parquet": paths.PROCESSED / "v2" / "KEN" / "osm" / "water_points_2024.parquet",
        "network_infrastructure.parquet": paths.PROCESSED / "v2" / "KEN" / "osm" / "network_infrastructure.parquet",
        "reconciliation_county_2024.csv": paths.PROCESSED / "v2" / "KEN" / "osm" / "reconciliation_county_2024.csv",
        "reconciliation_national_2024.csv": paths.PROCESSED / "v2" / "KEN" / "osm" / "reconciliation_national_2024.csv",
        "validation_KEN_2022_v1_vs_v2.csv": paths.REPO_ROOT / "reports" / "v2" / "validation_KEN_2022_v1_vs_v2.csv",
        "validation_KEN_2022_county_detail.csv": paths.REPO_ROOT / "reports" / "v2" / "validation_KEN_2022_county_detail.csv",
        "osm_approach.md": paths.REPO_ROOT / "docs" / "osm_approach.md",
    }
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for name, src in files.items():
        if src.exists():
            shutil.copy2(src, dest / name)
            copied.append(name)
    return copied


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--resolution", default="1km", choices=["1km", "100m"])
    ap.add_argument("--osm", type=Path, default=paths.REPO_ROOT / "osm_world_drinking_water.parquet")
    args = ap.parse_args(argv)
    global OUT
    if args.resolution != "1km":
        OUT = OUT.with_name(f"{OUT.name}_{args.resolution}")
    OUT.mkdir(parents=True, exist_ok=True)
    g = paths.PROCESSED / "global" / args.resolution

    fact = fact_table(args.resolution)
    fact.to_parquet(OUT / "population_served.parquet", index=False, compression="zstd")
    rung = fact[fact["is_rung"]].groupby(["unit_id", "year", "area", "service"], observed=True)["pct"].sum()
    print(f"population_served: {len(fact):,} rows; levels {fact['geo_level'].value_counts().to_dict()}; "
          f"rung sums {rung.min():.2f}-{rung.max():.2f} %, outside 99-101 %: {int(((rung - 100).abs() > 1).sum())}")

    units = geo_units(args.resolution)
    missing = set(fact["unit_id"].unique()) - set(units["unit_id"])
    print(f"geo_units: {len(units):,} rows; fact unit_ids without a geo_unit: {len(missing)}")
    from global_subnational import write_geoparquet
    write_geoparquet(units, OUT / "geo_units.parquet")

    if (g / "points_population.parquet").exists():
        pts = pd.read_parquet(g / "points_population.parquet")
        pts = pts.rename(columns={"adm1_id": "adm1_unit_id", "adm2_id": "adm2_unit_id"})
        if "population_served" in pts:  # 100 m run: population estimates for every feature
            pts = pts.rename(columns={"flags": "estimate_flags"})  # name used by early test runs
            if args.osm.exists():  # features the input left without a country: listed, not estimated
                ids = pd.read_parquet(args.osm, columns=["feature_id"])["feature_id"]
                missing = ids[~ids.isin(pts["feature_id"])]
                pts = pd.concat([pts, pd.DataFrame({"feature_id": missing, "estimate_kind": "no_country",
                                                    "note": "no country in the input file"})], ignore_index=True)
            pts = pd.concat([pts, feature_estimates.describe(pts, country_inputs(g, args.resolution))], axis=1)
            for c in ("estimate_kind", "iso3", "source_class", "dependent_share_basis", "method", "confidence",
                      "algorithm", "limited_by", "inputs"):
                pts[c] = pts[c].astype("category")
            pts.to_parquet(OUT / "osm_feature_population.parquet", index=False, compression="zstd")
            feature_coverage(pts).to_csv(OUT / "osm_feature_coverage_by_country.csv", index=False)
            print(f"osm_feature_population: {len(pts):,} features, kinds {pts['estimate_kind'].value_counts().to_dict()}")
        else:
            pts.to_parquet(OUT / "osm_points_admin_units.parquet", index=False)
            print(f"osm_points_admin_units: {len(pts):,} points, {pts['adm1_unit_id'].notna().mean():.1%} inside an ADM1")

    crosswalk_with_counts(args.osm).to_csv(OUT / "source_crosswalk.csv", index=False)
    indicator_definitions().to_csv(OUT / "indicator_definitions.csv", index=False)
    capacity_parameters().to_csv(OUT / "capacity_parameters.csv", index=False)
    shutil.copy2(g / "diagnostics.csv", OUT / "subnational_diagnostics.csv")
    print("kenya_v2:", pack_kenya_v2(OUT / "kenya_v2"))


if __name__ == "__main__":
    main()
