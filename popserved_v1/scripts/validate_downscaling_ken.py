"""Out-of-sample test of sub-national downscaling for Kenya.

Predict 2022 county (ADM1) water-ladder shares from JMP 2022 national urban/rural estimates, the
WorldPop 2022 grid and a sub-national pattern, then compare with the KDHS 2022 county estimates.

Scenarios
  M0 urban/rural only        no sub-national information (every county = national urban/rural shares)
  M1 provinces, KDHS 2014    8-province pattern from an 8-year-older survey (realistic out-of-sample)
  M2 provinces, KDHS 2022    same-year provinces -> tests disaggregation of provinces into counties
  M3 counties, KDHS 2022     in-sample upper bound (pattern = the validation data itself)
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import downscale, paths, sources, spatial  # noqa: E402
from popserved.ingest import dhs, jmp  # noqa: E402

YEAR, ISO3 = 2022, "KEN"
t0 = time.time()
world = jmp.read_estimates(sources.jmp_file("WLD"))
grid = spatial.PopulationGrid(sources.worldpop_file(ISO3, YEAR))
adm1 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM1.geojson")
adm2 = spatial.read_geojson(paths.RAW / "boundaries" / "geoBoundaries-KEN-ADM2.geojson")

row = world[(world.iso3 == ISO3) & (world.year == YEAR)].iloc[0]
blocks, btr = grid.block_sums(10)
urban, thr = spatial.classify_urban_blocks(blocks, btr, row.prop_u / 100)
counts = grid.zone_counts({"adm1": adm1, "adm2": adm2}, urban_blocks=urban)
print(f"grid pass {time.time() - t0:.0f}s, urban density threshold {thr:.0f}/km2, WorldPop total {counts['pop'].sum():,.0f}")

d = dhs.to_water_ladder(dhs.subnational("KE"))
names = dhs.match_names(sorted(d.loc[d.level == 2, "region"].unique()) + ["Nairobi"], [n for n, _ in adm1])
county_to_prov = {names[r]: p for r, p in d.loc[(d.survey_id == "KE2022DHS") & (d.level == 2), ["region", "parent"]].values}
county_to_prov["Nairobi"] = "Nairobi"
counts["province"] = counts["adm1"].map(county_to_prov)

national, rungs = downscale.national_rungs(world, ISO3, YEAR)
nat_pop = row.pop_t * 1000


def survey_table(survey_id, level):
    s = d[d.survey_id == survey_id]
    s = s[(s.level == level) | ((s.region == "Nairobi") & (level == 2))]
    s = s.assign(region=s.region.map(lambda r: names.get(r, r) if level == 2 else r))
    return s.set_index("region")[rungs]


truth = survey_table("KE2022DHS", 2)
scenarios = {
    "M0 urban/rural only": ("province", None, None),
    "M1 provinces KDHS 2014": ("province", survey_table("KE2014DHS", 1), downscale.national_rungs(world, ISO3, 2014)[0]),
    "M2 provinces KDHS 2022": ("province", survey_table("KE2022DHS", 1), national),
    "M3 counties KDHS 2022 (in-sample)": ("adm1", truth, national),
}
rows, preds = [], {}
for name, (zone_col, pattern, sn) in scenarios.items():
    c = counts.assign(zone=counts[zone_col])
    res = downscale.fit(c, national, nat_pop, zone_survey=pattern, survey_national=sn, rungs=rungs)
    pred = res.served(["adm1"]).set_index("adm1")
    preds[name] = pred
    for r in rungs:
        p, t = pred[f"pct_{r}"].reindex(truth.index), truth[r]
        w = pred["total"].reindex(truth.index)
        ok = p.notna() & t.notna()
        rows.append({"scenario": name, "rung": r, "counties": int(ok.sum()),
                     "mae_pp": (p - t)[ok].abs().mean(),
                     "pop_weighted_mae_pp": np.average((p - t)[ok].abs(), weights=w[ok]),
                     "pearson_r": np.corrcoef(p[ok], t[ok])[0, 1],
                     "max_margin_err_pp": res.diagnostics["max_margin_err_pp"]})
out = pd.DataFrame(rows)
out.to_csv(paths.REPO_ROOT / "reports" / "downscaling_validation_KEN_2022.csv", index=False)
pd.set_option("display.width", 200)
print(out.round(3).to_string(index=False))
# county detail for the realistic scenario
det = preds["M1 provinces KDHS 2014"][[f"pct_{r}" for r in rungs]].round(1).join(truth.add_prefix("dhs_"))
det.to_csv(paths.REPO_ROOT / "reports" / "downscaling_KEN_2022_county_detail.csv")
print(f"done in {time.time() - t0:.0f}s")
