"""Global sub-national population served (ADM1 + ADM2) for every JMP country, one year.

    # quick global run, WorldPop 1 km (~1 h on 8 workers, ~0.5 GB of downloads)
    .venv/bin/python scripts/global_subnational.py --resolution 1km --workers 8

    # full run, WorldPop 100 m, plus 1 km catchment population of every OSM access point (overnight,
    # ~25 GB of downloads; resumable: rerun the same command after an interruption)
    .venv/bin/python scripts/global_subnational.py --resolution 100m --workers 6 \
        --points osm_world_drinking_water.parquet

Per-country results go to data/processed/global/<resolution>/countries/<ISO3>/ (skipped when already
done unless --force); the merged tables go to data/processed/global/<resolution>/:

  population_served_subnational.parquet  long table, one row per unit x area x service x indicator
  admin_units.parquet                    GeoParquet of the ADM1/ADM2 units (simplified geometry)
  points_population.parquet              OSM access points -> ADM1/ADM2 unit (+ catchment population at 100 m)
  diagnostics.csv                        one row per country: method, DHS survey, checks, runtime, errors
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import feature_estimates, paths, sources, spatial, subnational  # noqa: E402
from popserved.ingest import boundaries, dhs, jmp, un  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
FACTOR = {"1km": 1, "100m": 10}
# countries without a WorldPop R2025A 100 m raster: (WorldPop iso3, dataset, year) of the raster to use instead;
# every raster is rescaled to the JMP/UN WPP 2024 total, so only the spatial pattern comes from it
RASTER_FALLBACK = {"XKX": ("KOS", "cic2020_100m", 2020), "VAT": ("ITA", None, None)}


def load_adm(iso3: str, simplified: bool = True) -> tuple[dict, list[dict]]:
    """Reporting layers keyed by geoBoundaries shapeID, plus unit records for admin_units.parquet."""
    from shapely.geometry import shape

    layers, units = {}, []
    for level in ("ADM1", "ADM2"):
        if iso3 not in boundaries.catalogue(level):
            continue
        path, meta = boundaries.geoboundaries(iso3, level, simplified=simplified)
        feats = json.loads(path.read_text())["features"]
        geoms = [(f["properties"]["shapeID"], shape(f["geometry"]).buffer(0)) for f in feats if f.get("geometry")]
        layers[level.lower()] = geoms
        for f, (uid, g) in zip(feats, geoms):
            p = f["properties"]
            units.append({"unit_id": uid, "geo_level": level.lower(), "iso3": iso3, "name": p.get("shapeName"),
                          "shape_iso": p.get("shapeISO") or None, "geometry": g.wkb,
                          "boundary_id": meta["boundaryID"], "boundary_simplified": simplified, "boundary_year": meta["boundaryYearRepresented"],
                          "boundary_source": meta["boundarySource"], "boundary_license": meta["boundaryLicense"]})
    return layers, units


def run_one(iso3: str, year: int, resolution: str, outroot: Path, use_dhs: bool, points: pd.DataFrame | None,
            radius_m: float, capacity_cap: bool = True) -> dict:
    out = outroot / "countries" / iso3
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    diag = {"iso3": iso3, "year": year, "resolution": resolution}
    try:
        world = jmp.read_estimates(sources.jmp_file("WLD"))
        has_jmp = ((world["iso3"] == iso3) & (world["year"] == year)).any()
        adm, units = load_adm(iso3)
        raster, raster_note = population_raster(iso3, year, resolution)
        if raster_note:
            diag["raster_fallback_source"] = raster_note
        res = None
        if raster is None:
            diag["subnational"] = "skipped: no population raster"
            if points is not None and len(points):
                p = points[["feature_id", "iso3"]].assign(estimate_kind="no_population_raster",
                                                          note="no WorldPop raster covers this country")
                p.to_parquet(out / "points.parquet", index=False)
                diag["n_points"] = len(p)
        elif "adm1" in adm and has_jmp:
            res, adm, raster = subnational_stage(iso3, year, resolution, world, adm, units, raster, use_dhs, out)
            diag.update(res["diagnostics"])
            diag.update(n_adm1=len(adm["adm1"]), n_adm2=len(adm.get("adm2", [])))
        else:
            diag["subnational"] = "skipped: " + ("no geoBoundaries ADM1" if "adm1" not in adm else f"no JMP {year} row")
        if raster is not None and points is not None and len(points):
            diag.update(feature_stage(points, iso3, year, resolution, world, adm, raster, res, out,
                                      radius_m, capacity_cap))
        diag["status"] = "ok" if res is not None else ("points_only" if points is not None and len(points) else "skipped")
    except Exception as err:  # noqa: BLE001 - one country failing must not stop the global run
        diag.update(status="error", error=f"{type(err).__name__}: {err}", traceback=traceback.format_exc(limit=3))
    diag["seconds_total"] = round(time.time() - t0, 1)
    (out / "diagnostics.json").write_text(json.dumps(diag, indent=2, default=str))
    return diag


def population_raster(iso3: str, year: int, resolution: str) -> tuple[Path | None, str | None]:
    """WorldPop raster for the country, a documented substitute (RASTER_FALLBACK), or None."""
    try:
        return sources.worldpop_file(iso3, year, resolution=resolution), None
    except LookupError:
        if iso3 not in RASTER_FALLBACK:
            return None, None
        wp_iso, dataset, wp_year = RASTER_FALLBACK[iso3]
        if dataset:
            return (sources.worldpop_file(wp_iso, wp_year, dataset=dataset),
                    f"WorldPop {dataset} {wp_year} ({wp_iso}), rescaled")
        return sources.worldpop_file(wp_iso, year, resolution=resolution), f"WorldPop {wp_iso} raster"


def subnational_stage(iso3, year, resolution, world, adm, units, raster, use_dhs, out):
    pattern = dhs.survey_pattern(iso3) if use_dhs else None
    try:
        res = subnational.run_country(iso3, year, world, raster, FACTOR[resolution], adm, pattern=pattern,
                                      model_dir=out / "models")
    except ValueError:  # a few 1 km rasters are empty (e.g. KIR in R2025A): use the 100 m one
        if resolution == "100m":
            raise
        raster = sources.worldpop_file(iso3, year, resolution="100m")
        res = subnational.run_country(iso3, year, world, raster, FACTOR["100m"], adm, pattern=pattern,
                                      model_dir=out / "models")
        res["diagnostics"]["raster_fallback"] = "100m"
    factor = FACTOR["100m"] if "raster_fallback" in res["diagnostics"] else FACTOR[resolution]
    # people outside every ADM1 polygon: islands lost by simplification -> full geometry; islands
    # missing from the boundary data (atolls) -> nearest unit within ~50 km
    for simplified, near in ((False, 0.05), (False, 0.5)):
        if res["diagnostics"]["pop_outside_adm1_pct"] <= 1:
            break
        adm, units = load_adm(iso3, simplified=simplified)
        fallback = res["diagnostics"].get("raster_fallback")
        res = subnational.run_country(iso3, year, world, raster, factor, adm, pattern=pattern,
                                      model_dir=out / "models", nearest_within_deg=near)
        if fallback:
            res["diagnostics"]["raster_fallback"] = fallback
    res["rows"].to_parquet(out / "rows.parquet", index=False)
    # unit population and ADM2 -> ADM1 parent (the ADM1 holding most of its people)
    c = res["counts"]
    upop = pd.concat([c.groupby(lvl)["pop"].sum() for lvl in adm]) * res["scale"]
    u = pd.DataFrame(units)
    u["population"] = u["unit_id"].map(upop)
    if "adm2" in adm:
        par = (c.dropna(subset=["adm1", "adm2"]).groupby(["adm2", "adm1"])["pop"].sum().reset_index()
               .sort_values("pop").groupby("adm2").tail(1).set_index("adm2")["adm1"])
        u["parent_unit_id"] = u["unit_id"].map(par)
    u.loc[u["geo_level"].eq("adm1"), "parent_unit_id"] = iso3
    u.to_parquet(out / "units.parquet", index=False)
    return res, adm, raster


def feature_stage(points, iso3, year, resolution, world, adm, raster, res, out,
                  radius_m=1000.0, capacity_cap=True) -> dict:
    """Admin unit of every feature; at 100 m also its population estimates (popserved.feature_estimates)."""
    if resolution != "100m":
        lon, lat = points["lon"].to_numpy(), points["lat"].to_numpy()
        p = points[["feature_id", "iso3"]].copy()
        for level, layer in adm.items():
            p[f"{level}_unit_id"] = subnational.assign_points(lon, lat, layer)
        p.to_parquet(out / "points.parquet", index=False)
        return {"n_points": len(p)}
    if "raster_fallback" in (res or {}).get("diagnostics", {}):
        raster = sources.worldpop_file(iso3, year, resolution="100m")
    grid = spatial.PopulationGrid(raster, strip_rows=subnational.strip_rows_for(raster, 10))
    if res is not None and FACTOR[resolution] == 10:
        scale, urban, btr = res["scale"], res["urban_blocks"], res["block_transform"]
    else:  # no sub-national model (territories): urban mask and scale from the grid and JMP alone
        w = world[world["iso3"] == iso3].sort_values("year")
        blocks, btr = grid.block_sums(10)
        prop_u = float(w["prop_u"].iloc[-1]) if len(w) else 50.0
        urban, _ = spatial.classify_urban_blocks(blocks, btr, prop_u / 100)
        scale = float(w["pop_t"].iloc[-1]) * 1000 / blocks.sum() if len(w) and blocks.sum() > 0 else 1.0
    p = feature_estimates.estimate(points, grid, scale, urban, btr, iso3, year, adm=adm,
                                   rows=res["rows"] if res is not None else None,
                                   access_radius_m=radius_m, capacity_cap=capacity_cap)
    p.to_parquet(out / "points.parquet", index=False)
    acc = p["estimate_kind"].eq("access_point")
    return {"n_points": len(p), "n_access_points": int(acc.sum()),
            "points_outside_adm1_pct": 100 * float(p["adm1_unit_id"].isna().mean()) if "adm1_unit_id" in p else None,
            "access_served_total": float(p.loc[acc, "population_served"].sum())}


# territories that the OSM file tags with the parent country but that have their own population raster
REGION_TO_ISO3 = {"US-PR": "PRI", "US-VI": "VIR", "US-GU": "GUM", "US-AS": "ASM", "US-MP": "MNP",
                  "FR-RE": "REU", "FR-971": "GLP", "FR-972": "MTQ", "FR-973": "GUF", "FR-GF": "GUF",
                  "FR-976": "MYT", "FR-YT": "MYT", "FR-NC": "NCL", "FR-PF": "PYF", "FR-PM": "SPM",
                  "FR-WF": "WLF", "FR-BL": "BLM", "FR-MF": "MAF", "CN-HK": "HKG", "CN-r20044132": "HKG",
                  "CN-MO": "MAC", "NL-AW": "ABW", "NL-CW": "CUW", "NL-SX": "SXM"}


def load_points(path: Path, iso2_to_iso3: dict) -> dict[str, pd.DataFrame]:
    """Every feature of the OSM drinking-water file, grouped by ISO3."""
    cols = ["feature_id", "lon", "lat", "country", "region", "layer", "feature_type", "kept", "included",
            "availability", "jmp_source", "reason", "duplicate_of"]
    df = pd.read_parquet(path, columns=cols)
    df["iso3"] = df["region"].map(REGION_TO_ISO3).fillna(df["country"].map({**iso2_to_iso3, "XK": "XKX", "TW": "TWN"}))
    df = df.drop(columns="region")
    print(f"features: {len(df):,}, {df['iso3'].isna().sum():,} without a country match")
    return {k: g.drop(columns=["country"]) for k, g in df.dropna(subset=["iso3"]).groupby("iso3")}


def merge(outroot: Path) -> None:
    dirs = sorted(d for d in (outroot / "countries").iterdir() if d.is_dir())
    diag = pd.DataFrame([json.loads((d / "diagnostics.json").read_text()) for d in dirs
                         if (d / "diagnostics.json").exists()])
    diag.drop(columns=["traceback"], errors="ignore").to_csv(outroot / "diagnostics.csv", index=False)
    for name, target in (("rows", "population_served_subnational"), ("units", "admin_units"),
                         ("points", "points_population")):
        files = [d / f"{name}.parquet" for d in dirs if (d / f"{name}.parquet").exists()]
        if not files:
            continue
        df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
        if name == "units":
            write_geoparquet(df, outroot / f"{target}.parquet")
        else:
            df.to_parquet(outroot / f"{target}.parquet", index=False)
        print(f"{target}: {len(df):,} rows from {len(files)} countries")
    print("countries by status:", diag["status"].value_counts().to_dict())
    err = diag["status"].eq("error")
    if err.any():
        print(diag.loc[err, ["iso3", "error"]].to_string(index=False))


def write_geoparquet(df: pd.DataFrame, path: Path) -> None:
    """GeoParquet 1.0 (WKB, WGS 84), readable by geopandas/DuckDB/QGIS without extra tooling."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.Table.from_pandas(df, preserve_index=False)
    geo = {"version": "1.0.0", "primary_column": "geometry",
           "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Polygon", "MultiPolygon"],
                                    "crs": None}}}  # null CRS = OGC:CRS84 (lon/lat WGS 84) per the spec
    table = table.replace_schema_metadata({**(table.schema.metadata or {}), b"geo": json.dumps(geo).encode()})
    pq.write_table(table, path, compression="zstd")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resolution", choices=list(FACTOR), default="1km")
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--countries", help="comma-separated ISO3 (default: every JMP country)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--points", type=Path, help="OSM drinking-water GeoParquet (feature_id, lon, lat, country)")
    ap.add_argument("--radius-m", type=float, default=1000.0)
    ap.add_argument("--no-capacity-cap", action="store_true", help="access points: no design-capacity cap")
    ap.add_argument("--no-dhs", action="store_true", help="urban/rural only everywhere")
    ap.add_argument("--force", action="store_true", help="recompute countries already done")
    ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--run-name", help="output folder under data/processed/global (default: the resolution)")
    args = ap.parse_args(argv)

    outroot = paths.PROCESSED / "global" / (args.run_name or args.resolution)
    (outroot / "countries").mkdir(parents=True, exist_ok=True)
    if args.merge_only:
        return merge(outroot)
    world = jmp.read_estimates(sources.jmp_file("WLD"))
    w = world[(world["year"] == args.year) & world["pop_t"].gt(0)]
    todo = [c.strip().upper() for c in args.countries.split(",")] if args.countries else sorted(w["iso3"])
    # warm the shared caches once so workers do not race on them
    boundaries.catalogue("ADM1"), boundaries.catalogue("ADM2"), dhs.country_codes()
    done = {d.name for d in (outroot / "countries").iterdir()
            if (d / "diagnostics.json").exists() and json.loads((d / "diagnostics.json").read_text())["status"] != "error"}
    if not args.force:
        todo = [c for c in todo if c not in done]
    pts = {}
    if args.points:
        m49 = un.read_m49()
        pts = load_points(args.points, dict(zip(m49["iso2"], m49["iso3"])))
        if not args.countries:
            todo = sorted(set(todo) | (set(pts) - done if not args.force else set(pts)))
    # biggest countries first so the long ones do not end up running alone at the end
    order = w.set_index("iso3")["pop_t"].reindex(todo).fillna(0).sort_values(ascending=False).index.tolist()
    print(f"{len(order)} countries to run at {args.resolution} with {args.workers} workers -> {outroot}")
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(run_one, c, args.year, args.resolution, outroot, not args.no_dhs, pts.get(c),
                          args.radius_m, not args.no_capacity_cap): c for c in order}
        for i, f in enumerate(as_completed(futs), 1):
            d = f.result()
            msg = (f"{d.get('water_method', '')} {d.get('pattern_survey', '') or ''}".strip() if d["status"] == "ok"
                   else (d.get("error") or d.get("subnational", ""))[:120])
            if d.get("n_points"):
                msg += f" | {d['n_points']:,} features"
            print(f"[{time.time() - t0:6.0f}s] {i}/{len(order)} {d['iso3']} {d['status']} "
                  f"{d['seconds_total']:.0f}s {msg}", flush=True)
    merge(outroot)


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    np.seterr(all="ignore")
    main()
