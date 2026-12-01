"""Kenya 2024 case study: top-down downscaling + bottom-up water-point estimates + reconciliation.

Outputs (data/processed/KEN/):
  water_ladder_adm1_2024.csv, water_ladder_adm2_2024.csv   population by water-ladder rung
  sanitation_ladder_adm1_2024.csv                          population by sanitation rung
  water_ladder_1km_2024.tif                                bands: total, then one band per rung (persons)
  water_points_2024.parquet                                WPdx+ points with population-served estimates
  reconciliation_2024.csv                                  bottom-up vs JMP control totals
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import downscale, paths, served, sources, spatial, systems, vocab  # noqa: E402
from popserved.ingest import dhs, jmp, un  # noqa: E402

ISO3, YEAR = "KEN", 2024
OUT = paths.PROCESSED / ISO3
OUT.mkdir(parents=True, exist_ok=True)
t0 = time.time()
log = lambda *a: print(f"[{time.time() - t0:5.0f}s]", *a)  # noqa: E731

world = jmp.read_estimates(sources.jmp_file("WLD"))
grid = spatial.PopulationGrid(sources.worldpop_file(ISO3, YEAR))
adm1 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM1.geojson")
adm2 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM2.geojson")

# ---------------------------------------------------------------- 1. top-down downscaling
d = dhs.to_water_ladder(dhs.subnational("KE"))
names = dhs.match_names(sorted(d.loc[d.level == 2, "region"].unique()) + ["Nairobi"], [n for n, _ in adm1])
s22 = d[(d.survey_id == "KE2022DHS") & ((d.level == 2) | (d.region == "Nairobi"))]
pattern = s22.assign(region=s22.region.map(names)).set_index("region")[["at_least_basic", "limited", "unimproved", "surface_water"]]

res, art = downscale.run_country(ISO3, YEAR, world, grid, {"adm1": adm1, "adm2": adm2}, "adm1",
                                 pattern=pattern, pattern_year=2022)
log("water downscaled:", res.diagnostics)
w1 = res.served(["adm1"])
# ADM1 (RCMRD) and ADM2 (IEBC) come from different sources: report ADM2 on its own and attach the
# county holding most of its population (boundary slivers otherwise create spurious combinations)
parent = res.counts.groupby(["adm2", "adm1"])["pop"].sum().reset_index().sort_values("pop").groupby("adm2").tail(1)
w2 = res.served(["adm2"]).merge(parent[["adm2", "adm1"]], on="adm2", how="left")
w1.to_csv(OUT / f"water_ladder_adm1_{YEAR}.csv", index=False)
w2.to_csv(OUT / f"water_ladder_adm2_{YEAR}.csv", index=False)
nat = w1[res.rungs + ["total"]].sum()
log("national check (persons):", nat.round(-3).to_dict())

downscale.save_model(res, art, OUT / f"model_water_{YEAR}", iso3=ISO3, year=YEAR,
                     zone_layer=paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM1.geojson",
                     population_raster=grid.path, pattern="KDHS 2022 counties (DHS API WS_SRCE_P_*)")
stack = downscale.block_raster(res, art, adm1)
profile = dict(driver="GTiff", height=stack.shape[1], width=stack.shape[2], count=stack.shape[0], dtype="float32",
               crs="EPSG:4326", transform=art["block_transform"], compress="deflate", nodata=0)
with rasterio.open(OUT / f"water_ladder_1km_{YEAR}.tif", "w", **profile) as dst:
    dst.write(stack)
    for i, name in enumerate(["total"] + res.rungs, start=1):
        dst.set_band_description(i, name)

# sanitation: urban/rural + county pattern from DHS sanitation indicators where available
san = dhs.subnational("KE", dhs.SANITATION_LADDER)
s = san[(san.survey_id == "KE2022DHS") & ((san.level == 2) | (san.region == "Nairobi"))]
sp = s.assign(region=s.region.map(names)).pivot_table(index="region", columns="rung", values="pct")
sp["unimproved_or_od"] = 100 - sp["at_least_basic"] - sp["limited"]
nat_s, rungs_s = downscale.national_rungs(world, ISO3, YEAR, "sanitation")
# collapse JMP unimproved + open defecation so rungs match the DHS pattern
collapse = lambda v: {"at_least_basic": v["at_least_basic"], "limited": v["limited"],  # noqa: E731
                      "unimproved_or_od": v["unimproved"] + v["open_defecation"]}
row = world[(world.iso3 == ISO3) & (world.year == YEAR)].iloc[0]
res_s = downscale.fit(res.counts.assign(pop=res.counts["pop"] / res.scale), {k: collapse(v) for k, v in nat_s.items()},
                      row.pop_t * 1000, zone_survey=sp[["at_least_basic", "limited", "unimproved_or_od"]],
                      survey_national={k: collapse(v) for k, v in downscale.national_rungs(world, ISO3, 2022, "sanitation")[0].items()},
                      rungs=["at_least_basic", "limited", "unimproved_or_od"])
res_s.served(["adm1"]).to_csv(OUT / f"sanitation_ladder_adm1_{YEAR}.csv", index=False)
log("sanitation downscaled")

# ---------------------------------------------------------------- 2. bottom-up: WPdx+ water points
wp = pd.DataFrame(json.loads((paths.RAW / "wpdx" / "wpdx_plus_KEN.json").read_text()))
wp["lat"], wp["lon"] = wp.lat_deg.astype(float), wp.lon_deg.astype(float)
wp["source_type"] = [vocab.match_label(x)[0] if isinstance(x, str) else None for x in wp.water_source_clean]
# 'Sand or Sub-surface Dam' abstracts from riverbed sand (WHO compendium I.3); WPdx classes it improved
wp.loc[wp.water_source_clean.eq("Sand or Sub-surface Dam"), "source_type"] = "other_improved"
wp.loc[wp.water_source_clean.eq("Piped Water"), "source_type"] = "public_tap_standpipe"
status = wp.status_clean.fillna("")
wp["functional"] = np.where(status.isin(["Functional", "Functional, needs repair"]), True,
                            np.where(status.eq(""), np.nan, False)).astype(object)
wp["functional"] = wp["functional"].map({True: True, False: False})
wp["technology"] = wp.water_tech_clean.fillna(wp._water_tech_category)
wp["system_kind"] = "water_point"
wp["iso3"], wp["year"] = ISO3, YEAR
log(f"WPdx points: {len(wp):,} | functional {wp.functional.eq(True).sum():,} | source types:",
    wp.source_type.value_counts(dropna=False).to_dict())

c = grid.point_catchments(wp.lon.to_numpy(), wp.lat.to_numpy(), 1000, active=wp.functional.eq(True).to_numpy())
c = c * res.scale  # WorldPop -> UN WPP total
wp["catchment_population"], wp["shared_catchment_population"], wp["n_neighbours"] = c.local_pop, c.shared_pop, c.n_neighbours
hh = un.household_size_lookup(un.read_household_size(), YEAR)
est = systems.estimate_population_served(wp, household_size=hh)
est.drop(columns=["lat_deg", "lon_deg"]).to_parquet(OUT / f"water_points_{YEAR}.parquet", index=False)
log("water points estimated:", est.method.value_counts().to_dict())

# benchmark against WPdx's own estimates (functional points)
f = est[est.functional.eq(True)].copy()
f["wpdx_served"] = pd.to_numeric(f.served_population, errors="coerce")
f["wpdx_local"] = pd.to_numeric(f.local_population, errors="coerce")
ok = f.wpdx_served.notna()
bench = {
    "functional_points": int(len(f)),
    "corr_served_vs_wpdx": float(np.corrcoef(f.population_served[ok], f.wpdx_served[ok])[0, 1]),
    "corr_local_vs_wpdx_local": float(np.corrcoef(f.catchment_population[ok], f.wpdx_local[ok])[0, 1]),
    "median_ratio_served_to_wpdx": float((f.population_served[ok] / f.wpdx_served[ok].replace(0, np.nan)).median()),
    "sum_served_ours": float(f.population_served.sum()), "sum_served_wpdx": float(f.wpdx_served.sum()),
}
log("benchmark vs WPdx:", {k: round(v, 3) for k, v in bench.items()})

# ---------------------------------------------------------------- 3. reconciliation with JMP control totals
src = vocab.water_sources()
est["supply"] = np.where(est.source_type.map(src["piped"]).eq(True), "piped",
                         np.where(est.source_type.map(src["improved"]).eq(True), "non_piped_improved", "unimproved"))
est["urban"] = est.is_urban.eq("True")
ctrl = served.population_served(world[(world.iso3 == ISO3) & (world.year == YEAR)])
ctrl = ctrl[ctrl.service.eq("water") & ctrl.indicator.isin(["piped", "non_piped_improved", "unimproved"])
            & ctrl.area.isin(["urban", "rural"])]
ctrl = ctrl.assign(supply=ctrl.indicator, urban=ctrl.area.eq("urban"))
rec = systems.reconcile(est, ctrl, by=("urban", "supply"))
rec.to_csv(OUT / f"reconciliation_{YEAR}.csv", index=False)
pd.set_option("display.width", 200)
print(rec.round(3).to_string(index=False))
(paths.REPO_ROOT / "reports").mkdir(exist_ok=True)
pd.Series(bench).to_json(paths.REPO_ROOT / "reports" / "wpdx_benchmark_KEN_2024.json", indent=2)
log("done")
