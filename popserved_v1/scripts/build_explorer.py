"""Build the interactive explorer (reports/explorer.html) from popserved outputs.

Run after `popserved build`, `popserved validate` and scripts/kenya_case_study.py +
scripts/validate_downscaling_ken.py. Embeds all data in one self-contained HTML file.
"""

import base64
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio import features
import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.geometry.polygon import orient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import aggregate, downscale, jmp_rules, paths, sources, spatial  # noqa: E402
from popserved.ingest import dhs, jmp, un  # noqa: E402

ROOT = paths.REPO_ROOT
KEN = paths.PROCESSED / "KEN"
YEAR = 2024
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()  # noqa: E731


def d3_winding(g):
    """d3-geo reads rings by spherical winding: exterior rings must be clockwise, holes counter-clockwise.
    RFC 7946 GeoJSON (geoBoundaries) uses the opposite, which d3 renders as 'the globe minus the polygon'."""
    if isinstance(g, Polygon):
        return orient(g, sign=-1.0)
    if isinstance(g, MultiPolygon):
        return MultiPolygon([orient(p, sign=-1.0) for p in g.geoms])
    return g


def simplify(features_, tol, nd=3):
    out = []
    for name, geom in features_:
        g = d3_winding(shape(geom).simplify(tol, preserve_topology=True))
        gj = mapping(g)
        def rnd(c):
            return [rnd(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], nd), round(c[1], nd)]
        gj = {"type": gj["type"], "coordinates": rnd(gj["coordinates"])}
        out.append({"type": "Feature", "properties": {"name": name}, "geometry": gj})
    return {"type": "FeatureCollection", "features": out}


# ------------------------------------------------------------------ Kenya
adm1 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM1.geojson")
adm2 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM2.geojson")
w1 = pd.read_csv(KEN / f"water_ladder_adm1_{YEAR}.csv").set_index("adm1")
w2 = pd.read_csv(KEN / f"water_ladder_adm2_{YEAR}.csv").set_index("adm2")
s1 = pd.read_csv(KEN / f"sanitation_ladder_adm1_{YEAR}.csv").set_index("adm1")
rungs = ["at_least_basic", "limited", "unimproved", "surface_water"]
san_rungs = ["at_least_basic", "limited", "unimproved_or_od"]

d = dhs.to_water_ladder(dhs.subnational("KE"))
names = dhs.match_names(sorted(d.loc[d.level == 2, "region"].unique()) + ["Nairobi"], [n for n, _ in adm1])
truth = d[(d.survey_id == "KE2022DHS") & ((d.level == 2) | (d.region == "Nairobi"))]
truth = truth.assign(region=truth.region.map(names)).set_index("region")[rungs]

fc1 = simplify(adm1, 0.006)
for f in fc1["features"]:
    n = f["properties"]["name"]
    r = w1.loc[n]
    f["properties"].update({"total": round(float(r.total)), **{k: round(float(r[k])) for k in rungs},
                            **{f"pct_{k}": round(float(r[f"pct_{k}"]), 4) for k in rungs},
                            "san_basic_pct": round(float(s1.loc[n, "pct_at_least_basic"]), 1) if n in s1.index else None,
                            "san": {k: round(float(s1.loc[n, f"pct_{k}"]), 4) for k in san_rungs} if n in s1.index else None,
                            "dhs": {k: (None if pd.isna(truth.loc[n, k]) else float(truth.loc[n, k])) for k in rungs} if n in truth.index else None})
fc2 = simplify(adm2, 0.004)
for f in fc2["features"]:
    n = f["properties"]["name"]
    if n in w2.index:
        r = w2.loc[n]
        r = r.iloc[0] if isinstance(r, pd.DataFrame) else r
        f["properties"].update({"county": r.adm1, "total": round(float(r.total)), **{k: round(float(r[k])) for k in rungs},
                                **{f"pct_{k}": round(float(r[f"pct_{k}"]), 4) for k in rungs}})

# 1 km grid: populated cells, block-majority county and urban flag (model artefacts)
with rasterio.open(KEN / f"water_ladder_1km_{YEAR}.tif") as src:
    total = src.read(1)
    btr = src.transform
model_meta = json.loads((KEN / f"model_water_{YEAR}" / "meta.json").read_text())
with rasterio.open(KEN / f"model_water_{YEAR}" / "urban_blocks.tif") as src:
    urban = src.read(1).astype(bool)
zone_names = [n for n, _ in adm1]
zid = features.rasterize(((g, i + 1) for i, (_, g) in enumerate(adm1)), out_shape=total.shape, transform=btr,
                         fill=0, dtype="int32")
cells = np.flatnonzero(total.ravel() > 0.5)
shares = pd.read_csv(KEN / f"model_water_{YEAR}" / "shares.csv")
share_tab = np.zeros((len(zone_names) + 1, 2, len(rungs)), dtype="float32")
for (z, u, r), pct in shares.set_index(["zone", "urban", "rung"])["pct"].items():
    if z in zone_names:
        share_tab[zone_names.index(z) + 1, int(bool(u)), rungs.index(r)] = pct / 100
# cells outside every county polygon (coastline slivers) use the national urban/rural average
nat = downscale.national_rungs(jmp.read_estimates(sources.jmp_file("WLD")), "KEN", YEAR)[0]
share_tab[0, 1] = [nat["urban"][r] / 100 for r in rungs]
share_tab[0, 0] = [nat["rural"][r] / 100 for r in rungs]
zone_byte = (zid.ravel()[cells] & 0x7F) | (urban.ravel()[cells].astype(np.int32) << 7)
grid = {"x0": btr.c, "y0": btr.f, "dx": btr.a, "dy": btr.e, "nx": int(total.shape[1]), "ny": int(total.shape[0]),
        "idx": b64(cells.astype("uint32")), "pop": b64(total.ravel()[cells].astype("float32")),
        "zone": b64(zone_byte.astype("uint8")), "shares": share_tab.round(5).tolist(),
        "urban_threshold": model_meta["diagnostics"]["urban_density_threshold_per_km2"]}

# water points
wp = pd.read_parquet(KEN / f"water_points_{YEAR}.parquet")
src_names = sorted(wp.source_type.fillna("unknown").unique())
tech = wp.technology.fillna("unknown").str.split(" - ").str[0]
tech_names = sorted(tech.unique())
func = np.where(wp.functional.eq(True), 1, np.where(wp.functional.eq(False), 0, 2))


def containing_unit(units, missing):
    """Index of the full-resolution polygon containing each point (`missing` when none does)."""
    out = np.full(len(wp), missing, dtype=np.int64)
    for i, (_, g) in enumerate(units):
        out[(out == missing) & shapely.contains_xy(shape(g), wp.lon.values, wp.lat.values)] = i
    return out


points = {"adm1": b64(containing_unit(adm1, 255).astype("uint8")), "adm2": b64(containing_unit(adm2, 65535).astype("uint16")),
          "adm2_names": [n for n, _ in adm2], "n": len(wp), "lon": b64(wp.lon.astype("float32")), "lat": b64(wp.lat.astype("float32")),
          "func": b64(func.astype("uint8")), "served": b64(wp.population_served.fillna(0).astype("float32")),
          "served_hi": b64(wp.population_served_high.fillna(0).astype("float32")),
          "local": b64(wp.catchment_population.fillna(0).astype("float32")),
          "wpdx_served": b64(pd.to_numeric(wp.served_population, errors="coerce").fillna(-1).astype("float32")),
          "cap": b64(wp.capacity.fillna(0).astype("float32")),
          "src": b64(wp.source_type.fillna("unknown").map({s: i for i, s in enumerate(src_names)}).astype("uint8")),
          "tech": b64(tech.map({s: i for i, s in enumerate(tech_names)}).astype("uint8")),
          "src_names": src_names, "tech_names": tech_names,
          "status_names": ["non-functional", "functional", "unknown"]}

val = pd.read_csv(ROOT / "reports" / "downscaling_validation_KEN_2022.csv")
detail = pd.read_csv(ROOT / "reports" / "downscaling_KEN_2022_county_detail.csv").set_index("adm1")
rec = pd.read_csv(KEN / f"reconciliation_{YEAR}.csv")
bench = json.loads((ROOT / "reports" / "wpdx_benchmark_KEN_2024.json").read_text())

# downscaling scatter for all scenarios (re-fit quickly for 2022 to export county predictions)
world = jmp.read_estimates(sources.jmp_file("WLD"))
grid22 = spatial.PopulationGrid(sources.worldpop_file("KEN", 2022))
row22 = world[(world.iso3 == "KEN") & (world.year == 2022)].iloc[0]
blocks, bt = grid22.block_sums(10)
urb22, _ = spatial.classify_urban_blocks(blocks, bt, row22.prop_u / 100)
counts22 = grid22.zone_counts({"adm1": adm1}, urban_blocks=urb22)
c2p = {names[r]: p for r, p in d.loc[(d.survey_id == "KE2022DHS") & (d.level == 2), ["region", "parent"]].values}
c2p["Nairobi"] = "Nairobi"
counts22["province"] = counts22["adm1"].map(c2p)
nat22, _ = downscale.national_rungs(world, "KEN", 2022)


def prov(sid):
    s = d[(d.survey_id == sid) & (d.level == 1)]
    return s.set_index("region")[rungs]


scen = {"Urban/rural only": ("province", None, None),
        "+ provinces, KDHS 2014": ("province", prov("KE2014DHS"), downscale.national_rungs(world, "KEN", 2014)[0]),
        "+ provinces, KDHS 2022": ("province", prov("KE2022DHS"), nat22),
        "+ counties, KDHS 2022 (in-sample)": ("adm1", truth, nat22)}
scatter = {}
for nm, (zc, pat, sn) in scen.items():
    r = downscale.fit(counts22.assign(zone=counts22[zc]), nat22, row22.pop_t * 1000, zone_survey=pat,
                      survey_national=sn, rungs=rungs).served(["adm1"]).set_index("adm1")
    scatter[nm] = {k: [[c, round(float(r.loc[c, f"pct_{k}"]), 2), float(truth.loc[c, k])] for c in truth.index
                       if c in r.index and pd.notna(truth.loc[c, k])] for k in rungs}

kenya = {"year": YEAR, "rungs": rungs, "adm1": fc1, "adm2": fc2, "grid": grid, "zones": zone_names, "points": points,
         "national": {k: float(w1[k].sum()) for k in rungs + ["total"]},
         "validation": {"metrics": val.round(3).to_dict(orient="records"), "scatter": scatter},
         "reconciliation": rec.round(1).replace({np.nan: None}).to_dict(orient="records"), "benchmark": bench}

# ------------------------------------------------------------------ world
ps = pd.read_parquet(paths.PROCESSED / "population_served_country.parquet")
ps = ps[ps.area == "total"]
years = list(range(2000, 2025))
meta = world.drop_duplicates("iso3").set_index("iso3")
m49 = un.read_m49()
want = {"water": ["safely_managed", "basic", "at_least_basic", "limited", "unimproved", "surface_water"],
        "sanitation": ["safely_managed", "basic", "at_least_basic", "limited", "unimproved", "open_defecation"],
        "hygiene": ["basic", "limited", "no_facility"]}
countries = {}
for iso, g in ps.groupby("iso3"):
    rec_ = {"name": meta.loc[iso, "name"], "region": meta.loc[iso, "region_sdg"],
            "pop": [None] * len(years)}
    pv = g.pivot_table(index="year", columns=["service", "indicator"], values="pct").reindex(years)
    popv = g.groupby("year")["area_population"].first().reindex(years)
    rec_["pop"] = [None if pd.isna(v) else round(float(v)) for v in popv]
    for svc, inds in want.items():
        rec_[svc] = {i: [None if pd.isna(v) else round(float(v), 2) for v in pv.get((svc, i), pd.Series(index=years, dtype=float))]
                     for i in inds if (svc, i) in pv.columns}
    countries[iso] = rec_
reg = pd.read_parquet(paths.PROCESSED / "population_served_regions.parquet")
reg = reg[(reg.area == "total") & reg.grouping.isin(["world", "region_sdg"])]
regions = {}
for rname, g in reg.groupby("region"):
    pv = g.pivot_table(index="year", columns=["service", "indicator"], values="population").reindex(years)
    regions[rname] = {svc: {i: [None if pd.isna(v) else round(float(v)) for v in pv.get((svc, i), pd.Series(index=years, dtype=float))]
                            for i in inds if (svc, i) in pv.columns} for svc, inds in want.items()}
    regions[rname]["pop"] = [round(float(v)) for v in g.groupby("year")["area_population"].first().reindex(years)]
topo = json.loads((paths.RAW / "boundaries" / "world-atlas-countries-110m.json").read_text())
m49_raw = pd.read_html(paths.RAW / "un" / "m49_overview.html", attrs={"id": "downloadTableEN"})[0]
num_to_iso = {f"{int(c):03d}": i for c, i in zip(m49_raw["M49 Code"], m49_raw["ISO-alpha3 Code"]) if isinstance(i, str)}
world_out = {"years": years, "countries": countries, "regions": regions, "topo": topo, "num_to_iso3": num_to_iso}

# ------------------------------------------------------------------ query database: every indicator x area x year
areas = ["total", "urban", "rural"]


def cube(df, unit, units, keys):
    """pct (float32; NaN = no estimate) shaped indicator x area x unit x year, and the area population
    (float32; -1 = unknown) shaped area x unit x year. People = pct / 100 x area population."""
    df = df.assign(key=df.service + ":" + df.indicator)
    pct = df.set_index(["key", "area", unit, "year"])["pct"].reindex(pd.MultiIndex.from_product([keys, areas, units, years]))
    pop = (df.drop_duplicates(["area", unit, "year"]).set_index(["area", unit, "year"])["area_population"]
           .reindex(pd.MultiIndex.from_product([areas, units, years])))
    return b64(pct.to_numpy(dtype="float32")), b64(pop.fillna(-1).astype("float32"))


ps_all = pd.read_parquet(paths.PROCESSED / "population_served_country.parquet")
ind = ps_all[["service", "indicator", "is_rung"]].drop_duplicates().sort_values(["service", "indicator"])
keys = (ind.service + ":" + ind.indicator).tolist()
isos = sorted(ps_all.iso3.unique())
groupings = [g for g in aggregate.GROUPINGS if g != "world"]
group_names = {g: sorted(meta[g].dropna().unique()) for g in groupings}
c_pct, c_pop = cube(ps_all, "iso3", isos, keys)
reg_all = pd.read_parquet(paths.PROCESSED / "population_served_regions.parquet")
reg_all = reg_all.assign(unit=reg_all.grouping + "|" + reg_all.region)
units = reg_all[["grouping", "region", "unit"]].drop_duplicates().sort_values(["grouping", "region"])
r_pct, r_pop = cube(reg_all, "unit", units.unit.tolist(), keys)
db = {"years": years, "areas": areas, "indicators": [[s, i, bool(r)] for s, i, r in ind.values],
      "countries": {"iso3": isos, "name": [meta.loc[i, "name"] for i in isos],
                    "member": {g: [group_names[g].index(meta.loc[i, g]) if pd.notna(meta.loc[i, g]) else -1 for i in isos]
                               for g in groupings},
                    "pct": c_pct, "pop": c_pop},
      "groups": group_names,
      "regions": {"grouping": units.grouping.tolist(), "name": units.region.tolist(), "pct": r_pct, "pop": r_pop}}

# ------------------------------------------------------------------ validation (rules scatter)
summary = pd.read_csv(ROOT / "reports" / "validation_rules_summary.csv")
agg = pd.read_csv(ROOT / "reports" / "validation_aggregates.csv")
rules_scatter = {}
for f in sorted((paths.RAW / "jmp" / "country").glob("*.xlsx")):
    iso = f.name.split("_")[2]
    est = jmp_rules.estimate_country(jmp.read_data_summary(f), jmp.population_from_estimates(world, iso))
    ref = world[world.iso3 == iso].set_index("year")
    e = est[est.area == "t"].set_index("year")
    for var in ["wat_basal", "wat_sm", "wat_ns", "san_basal", "hyg_bas"]:
        pair = pd.concat([ref[f"{var}_t"], e[var]], axis=1).dropna()
        rules_scatter.setdefault(var, []).extend([[iso, int(y), round(float(a), 3), round(float(b), 3)] for y, (a, b) in pair.iterrows()])
validation = {"rules_summary": summary.round(4).to_dict(orient="records"), "aggregates": agg.round(3).to_dict(orient="records"),
              "rules_scatter": rules_scatter, "countries_validated": sorted({r[0] for v in rules_scatter.values() for r in v})}

data = {"kenya": kenya, "world": world_out, "db": db, "validation": validation,
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d"), "jmp_release": sources.JMP_RELEASE}


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


payload = json.dumps(clean(data), separators=(",", ":"), allow_nan=False)
template = (ROOT / "reports" / "explorer_template.html").read_text()
html = template.replace("/*__DATA__*/null", payload)
(ROOT / "reports" / "explorer.html").write_text(html)
print(f"explorer.html: {len(html) / 1e6:.1f} MB (data {len(payload) / 1e6:.1f} MB)")
