"""Numbers quoted in the schema document, read from a built package: collect_doc_stats.py <package dir> <out.json>"""
import json
import sys
from pathlib import Path

import pandas as pd

pkg, out = Path(sys.argv[1]), Path(sys.argv[2])
fact = pd.read_parquet(pkg / "population_served.parquet", columns=["unit_id", "geo_level", "iso3", "method"])
units = pd.read_parquet(pkg / "geo_units.parquet", columns=["unit_id", "geo_level"])
diag = pd.read_csv(pkg / "subnational_diagnostics.csv")
ok = diag[diag["status"] == "ok"]
s = {
    "rows_total": len(fact),
    "rows_by_level": fact["geo_level"].value_counts().to_dict(),
    "units_by_level": units["geo_level"].value_counts().to_dict(),
    "countries_subnational": int(ok["iso3"].nunique()),
    "countries_adm2": int((ok["n_adm2"] > 0).sum()),
    "countries_dhs": int((ok["water_method"] == "dhs_pattern").sum()),
    "dhs_list": ", ".join(f"{a} {int(y)}" for a, y in ok.loc[ok["water_method"] == "dhs_pattern", ["iso3", "pattern_year"]]
                          .sort_values("iso3").values),
    "water_sm_countries": int(ok["water_has_safely_managed"].fillna(False).astype(bool).sum()),
    "san_sm_countries": int(ok["sanitation_has_safely_managed"].fillna(False).astype(bool).sum()),
    "errors": diag.loc[diag["status"] == "error", "iso3"].tolist(),
}
f = pd.read_parquet(pkg / "osm_feature_population.parquet",
                    columns=["feature_id", "estimate_kind", "limited_by", "population_served", "adm1_unit_id",
                             "adm2_unit_id", "estimate_flags", "confidence"])
acc = f["estimate_kind"] == "access_point"
s.update({
    "features_total": len(f),
    "features_by_kind": f["estimate_kind"].value_counts().to_dict(),
    "features_with_served": int(f["population_served"].notna().sum()),
    "limited_by": f.loc[acc, "limited_by"].value_counts().to_dict(),
    "access_served_total": float(f.loc[acc, "population_served"].sum()),
    "pct_in_adm1": float(100 * f["adm1_unit_id"].notna().mean()),
    "pct_in_adm2": float(100 * f["adm2_unit_id"].notna().mean()),
    "outside_raster": int(f["estimate_flags"].fillna("").str.contains("outside_country_population_raster").sum()),
    "functionality_unknown_pct": float(100 * f.loc[acc, "estimate_flags"].fillna("").str.contains("functionality_unknown").mean()),
})
cov = pd.read_csv(pkg / "osm_feature_coverage_by_country.csv")
c = cov.dropna(subset=["ratio_served_to_jmp"])
c = c[c["jmp_people_collecting_off_premises"] > 0]
s.update({
    "coverage_countries": len(c),
    "coverage_median_ratio": float(c["ratio_served_to_jmp"].median()),
    "coverage_global_ratio": float(c["served"].sum() / c["jmp_people_collecting_off_premises"].sum()),
    "coverage_jmp_total": float(c["jmp_people_collecting_off_premises"].sum()),
    "coverage_top": c.sort_values("ratio_served_to_jmp", ascending=False).head(5)[["iso3", "ratio_served_to_jmp"]]
                     .round(3).values.tolist(),
})
cap = pd.read_csv(pkg / "capacity_parameters.csv")
s["capacity"] = cap.drop(columns=["note"]).fillna("").to_dict("records")
s["capacity_note"] = str(cap["note"].iloc[0])
out.write_text(json.dumps(s, indent=1, default=str))
print(json.dumps({k: v for k, v in s.items() if k not in ("capacity", "dhs_list")}, indent=1, default=str))
