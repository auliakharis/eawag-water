"""Command-line entry point:  popserved <command> [options]

  download   fetch JMP world/regions files (+ optional country files) and UN reference data
  build      country + regional population-served tables -> data/processed/
  validate   reproduce JMP estimates from data points and JMP aggregates -> reports/
  crosswalk  pool survey-label classifications from JMP country files -> reference CSVs
  downscale  population served by ADM1/ADM2 and on a ~1 km grid for one country-year
  query      population served by service level in a circle or polygon (needs a saved model)
"""

from __future__ import annotations

import argparse
import sys
import warnings

import pandas as pd

from . import aggregate, crosswalk, downscale, paths, served, sources, spatial, validation
from .ingest import boundaries, jmp, un

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")


def _world():
    return jmp.read_estimates(sources.jmp_file("WLD"))


def cmd_download(args):
    for code in ["WLD", "REG"] + [c.strip().upper() for c in (args.countries or "").split(",") if c.strip()]:
        print("JMP", code, "->", sources.jmp_file(code))
    un.read_m49()
    un.read_household_size()
    print("UN M49 and household size -> data/raw/un")


def cmd_build(args):
    paths.ensure_dirs()
    world = _world()
    ps = served.population_served(world)
    bad = served.check_ladders(ps)
    ps.to_parquet(paths.PROCESSED / "population_served_country.parquet", index=False)
    latest = ps[ps.year == ps.year.max()]
    latest.to_csv(paths.PROCESSED / f"population_served_country_{ps.year.max()}.csv", index=False)
    print(f"country table: {len(ps):,} rows, {ps.iso3.nunique()} countries, ladder violations: {len(bad)}")

    master = un.read_m49().set_index("iso3")["jmp_master_region"]
    agg = aggregate.aggregate(world, master)
    keep = ["grouping", "region", "year", "n_countries"] + [c for c in agg.columns if c.startswith(("pop_", "coverage_"))]
    shares = agg[["grouping", "region", "year"] + [c for c in agg.columns if c[:4] in ("wat_", "san_", "hyg_")]]
    reg_served = served.population_served_regions(agg)
    reg_served.to_parquet(paths.PROCESSED / "population_served_regions.parquet", index=False)
    agg[keep].to_parquet(paths.PROCESSED / "aggregation_coverage.parquet", index=False)
    shares.to_csv(paths.PROCESSED / "regional_shares.csv", index=False)
    w = reg_served[(reg_served.region == "World") & (reg_served.year == reg_served.year.max()) & (reg_served.area == "total")]
    print("World", reg_served.year.max(), "(billions):",
          w.set_index(["service", "indicator"])["population"].div(1e9).round(3).to_dict())


def cmd_validate(args):
    out = paths.REPO_ROOT / "reports"
    out.mkdir(exist_ok=True)
    world = _world()
    files = sorted((paths.RAW / "jmp" / "country").glob("*.xlsx"))
    if files:
        res = validation.validate_rules(files, world)
        res.to_csv(out / "validation_rules_by_country.csv", index=False)
        summary = validation.summarise_rules(res)
        summary.to_csv(out / "validation_rules_summary.csv")
        print(f"JMP rules re-estimation vs published ({len(files)} countries):\n", summary.to_string())
    reg = jmp.read_estimates(sources.jmp_file("REG"), level="region")
    agg = aggregate.aggregate(world, un.read_m49().set_index("iso3")["jmp_master_region"], groupings=["region_sdg", "world"])
    agg["region"] = agg["region"].replace({"World": "WORLD"})
    cols = ["wat_basal_t", "wat_lim_t", "wat_ns_t", "wat_pip_t", "wat_sm_u", "wat_sm_r", "wat_sm_t",
            "san_basal_t", "san_ns_t", "san_sm_t", "hyg_bas_t"]
    av = validation.validate_aggregates(agg, reg, "region", cols)
    av.to_csv(out / "validation_aggregates.csv", index=False)
    print("Aggregates vs JMP regions file (SDG regions + World, 2000-2024):\n", av.round(3).to_string(index=False))


def cmd_crosswalk(args):
    files = sorted((paths.RAW / "jmp" / "country").glob("*.xlsx"))
    for kind in ("water", "sanitation"):
        cw = crosswalk.build_label_crosswalk(files, kind)
        cw.to_csv(paths.REFERENCE / f"jmp_label_crosswalk_{kind}.csv", index=False)
        ag = crosswalk.matcher_agreement(cw, kind)
        cons = ag[(ag.share_of_label >= 0.8) & ~ag.harmonised_id.isin(["other_improved", "other_unimproved"])]
        rate = (cons.agree * cons.n_surveys).sum() / cons.n_surveys.sum()
        print(f"{kind}: {cw.label_norm.nunique():,} labels from {len(files)} countries; "
              f"rule-based matcher agrees with JMP on {rate:.1%} of consistently classified label uses")


def cmd_downscale(args):
    iso3, year = args.iso3.upper(), args.year
    world = _world()
    grid = spatial.PopulationGrid(sources.worldpop_file(iso3, year))
    layers, meta = {}, {}
    for level in args.levels.split(","):
        p, m = boundaries.geoboundaries(iso3, level)
        layers[level.lower()] = spatial.read_geojson(p)
        meta[level] = m
    zone = args.levels.split(",")[0].lower()
    res, art = downscale.run_country(iso3, year, world, grid, layers, zone, service=args.service)
    outdir = paths.PROCESSED / iso3
    outdir.mkdir(parents=True, exist_ok=True)
    for level in layers:
        res.served([level]).to_csv(outdir / f"{args.service}_ladder_{level}_{year}_urban_rural_only.csv", index=False)
    print(res.diagnostics)
    print("boundaries:", meta)
    print("note: no sub-national survey pattern applied (urban/rural only); see scripts/kenya_case_study.py")


def cmd_query(args):
    from . import query
    m = query.load_model(args.iso3, args.year, args.service)
    if args.geojson:
        import json
        gj = json.loads(open(args.geojson).read())
        geom = gj["features"][0]["geometry"] if gj.get("type") == "FeatureCollection" else gj.get("geometry", gj)
        res = query.served_within(m, geometry=geom)
    else:
        res = query.served_within(m, lon=args.lon, lat=args.lat, radius_km=args.radius_km)
    print(res.assign(population=res.population.round(0), pct=res.pct.round(1)).to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="popserved", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--countries", help="comma-separated ISO3 codes of JMP country files to fetch")
    d.set_defaults(func=cmd_download)
    sub.add_parser("build").set_defaults(func=cmd_build)
    sub.add_parser("validate").set_defaults(func=cmd_validate)
    sub.add_parser("crosswalk").set_defaults(func=cmd_crosswalk)
    ds = sub.add_parser("downscale")
    ds.add_argument("iso3")
    ds.add_argument("--year", type=int, default=2024)
    ds.add_argument("--levels", default="ADM1,ADM2")
    ds.add_argument("--service", default="water", choices=["water", "sanitation"])
    ds.set_defaults(func=cmd_downscale)
    q = sub.add_parser("query", help="population served by rung inside a circle or polygon (100 m grid)")
    q.add_argument("iso3")
    q.add_argument("--year", type=int, default=2024)
    q.add_argument("--service", default="water")
    q.add_argument("--lon", type=float)
    q.add_argument("--lat", type=float)
    q.add_argument("--radius-km", type=float, default=5)
    q.add_argument("--geojson", help="polygon (Feature, FeatureCollection or geometry) instead of a circle")
    q.set_defaults(func=cmd_query)
    args = ap.parse_args(argv)
    pd.set_option("display.width", 200)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
