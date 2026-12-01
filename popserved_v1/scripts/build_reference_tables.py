"""Package the country population series and everything read from the JMP files into deliverables/reference_tables/.

    .venv/bin/python scripts/build_reference_tables.py

  country_population.parquet   population per country x year, 2000-2024 (UN WPP 2024, with the JMP denominator)
  jmp_extract.parquet          one long table of every JMP value read from data/raw/jmp (see record_type)
  jmp_extract_summary.csv      per record_type: rows, countries, surveys, variables, years, sheets
"""

from __future__ import annotations

import re
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import crosswalk, paths, sources  # noqa: E402
from popserved.ingest import jmp, un  # noqa: E402

warnings.filterwarnings("ignore", module="openpyxl")

OUT = paths.REPO_ROOT / "deliverables" / "reference_tables"
TABS = {"wat": ("water", "Water"), "san": ("sanitation", "Sanitation"), "hyg": ("hygiene", "Hygiene"),
        "mh": ("menstrual_health", "Menstrual health")}
AREAS = {"t": "total", "u": "urban", "r": "rural"}
POPULATION_VARS = ("pop_t", "pop_f", "prop_u")  # pop_f (women 15-49): the regions file's menstrual health tab
SERVICE_OF = {"w": "water", "s": "sanitation", "h": "hygiene", "m": "menstrual_health"}
SHEET_SERVICE = {"Water Data": "water", "Sanitation Data": "sanitation", "Hygiene Data": "hygiene",
                 "Menstrual Health Data": "menstrual_health"}
COLUMNS = ["record_type", "source_file", "source_sheet", "geo_level", "iso3", "region", "name", "year", "service",
           "variable", "variable_label", "area", "dimension", "value", "value_text", "value_unit", "survey_id",
           "source_type", "survey_title", "used_in_estimates", "section", "label", "jmp_level1", "jmp_level2",
           "ownership", "harmonised_id"]


# --------------------------------------------------------------------------- country population

def country_population() -> pd.DataFrame:
    wpp = un.read_wpp_population()
    world, wpp = wpp[wpp["iso3"].isna()], wpp[wpp["iso3"].notna()]
    est = jmp.read_estimates(sources.jmp_file("WLD"))[["iso3", "name", "year", "pop_t", "prop_u"]]
    df = wpp.merge(est, on=["iso3", "year"], how="left", suffixes=("", "_jmp"))
    jmp_names = est.drop_duplicates("iso3").set_index("iso3")["name"]
    df["name"] = df["iso3"].map(jmp_names).fillna(df["name"])
    df["population_jmp"] = (df["pop_t"] * 1000).round()
    df = df.rename(columns={"prop_u": "pct_urban"})
    df["is_projection"] = df["year"] >= 2024  # WPP 2024: estimates to 2023, medium-variant projection from 2024
    df = df[["iso3", "name", "year", "population", "population_jmp", "pct_urban", "is_projection"]]
    df = df.sort_values(["iso3", "year"]).reset_index(drop=True)
    df = df.astype({"year": "int16", "population": "int64", "population_jmp": "Int64"})

    assert not df.duplicated(["iso3", "year"]).any() and df.groupby("iso3")["year"].nunique().eq(25).all()
    gap = df.groupby("year")["population"].sum() - world.set_index("year")["population"]
    assert gap.abs().max() < 1e4, f"countries do not sum to the WPP world total: {gap.abs().max()}"
    both = df[df["population_jmp"].notna() & df["iso3"].ne("CHN")]
    assert (both["population"] - both["population_jmp"]).abs().div(both["population"]).max() < 1e-4
    chn = df[df["iso3"].eq("CHN")].set_index("year")
    twn = df[df["iso3"].eq("TWN")].set_index("year")
    assert (chn["population"] + twn["population"] - chn["population_jmp"]).abs().max() < 10, "JMP China is no longer China + Taiwan"
    return df


# --------------------------------------------------------------------------- JMP world + regions files

def split_var(col: str) -> tuple[str, str | None]:
    if col in POPULATION_VARS:  # '_t' / '_u' here are not areas
        return col, None
    m = re.match(r"^(.*)_([tur])$", col)
    return (m[1], AREAS[m[2]]) if m else (col, None)


def variable_labels(path: Path) -> dict[str, str]:
    """Readable names from the formatted tabs, kept only where the column holds the same numbers as the raw tab."""
    labels = {"pop_t": "Population (thousands)", "pop_f": "Female population age 15-49 (thousands)", "prop_u": "% urban"}
    for tab, (_, sheet) in TABS.items():
        data = pd.read_excel(path, sheet_name=tab)
        shown = pd.read_excel(path, sheet_name=sheet, header=None)
        top = shown.index[shown.iloc[:, 1].astype(str).str.strip().eq("Year")][0]
        body = shown.iloc[top + 1:top + 1 + len(data)].reset_index(drop=True)
        for i, col in enumerate(data.columns):
            if i >= shown.shape[1] or not re.match(rf"^(arc_)?{tab}_", str(col)) or not isinstance(shown.iat[top, i], str):
                continue
            a, b = (pd.to_numeric(x.reset_index(drop=True), errors="coerce") for x in (data[col], body.iloc[:, i]))
            ok = a.notna() & b.notna()
            if ok.any() and (a[ok] - b[ok]).abs().max() < 1e-6:
                labels[split_var(col)[0]] = " ".join(shown.iat[top, i].split())
    return labels


def world_file_records(path: Path, level: str, labels: dict[str, str]) -> list[pd.DataFrame]:
    key = "iso3" if level == "country" else "region"
    out, grouping = [], []
    for tab, (service, _) in TABS.items():
        df = pd.read_excel(path, sheet_name=tab)
        values = [c for c in df.columns if re.match(rf"^(arc_)?{tab}_", str(c))]
        ids = [c for c in (key, "name", "year") if c in df.columns]
        for cols, svc in ((values, service), ([c for c in POPULATION_VARS if c in df.columns], None)):
            long = df.melt(id_vars=ids, value_vars=cols, var_name="col", value_name="raw")
            long["value"] = pd.to_numeric(long["raw"], errors="coerce")
            out.append(long[long["value"].notna()].drop(columns="raw").assign(service=svc, source_sheet=tab))
        if level == "country":
            region_cols = [c for c in df.columns if str(c).startswith("region_")]
            grouping.append(df[["iso3", "name"] + region_cols].melt(id_vars=["iso3", "name"], var_name="variable",
                                                                    value_name="value_text").assign(source_sheet=tab))
    est = pd.concat(out, ignore_index=True)
    # population and % urban repeat on every tab
    est = est.drop_duplicates([key, "year", "col", "service"], keep="first")
    parts = est["col"].map(split_var)
    est["variable"] = parts.str[0]
    est["area"] = parts.str[1]
    est["variable_label"] = est["variable"].map(labels)
    est["value_unit"] = np.select([est["col"].isin(["pop_t", "pop_f"]), est["variable"].str.contains(r"(?:^|_)arc_")],
                                  ["thousand_persons", "pct_points_per_year"], "pct")
    est = est.drop(columns="col").assign(record_type="estimate", geo_level=level, source_file=path.name)
    res = [est]
    if grouping:
        g = pd.concat(grouping, ignore_index=True).dropna(subset=["value_text"]).drop_duplicates(["iso3", "variable"])
        res.append(g.assign(record_type="country_grouping", geo_level=level, source_file=path.name))
    return res


# --------------------------------------------------------------------------- JMP country files

def data_summary_labels(path: Path) -> dict[str, str]:
    raw = pd.read_excel(path, sheet_name="Data Summary", header=None, nrows=5)
    out = {}
    for label, h in zip(raw.iloc[3], raw.iloc[4]):
        if isinstance(h, str) and isinstance(label, str) and re.match(r"^[wshm]_", h):
            out[re.sub(r"_[tur]$", "", h)] = " ".join(label.split())  # keyed with the service: 'ns' differs by service
    return out


def country_file_records(path: Path, labels: dict[str, str], ds_labels: dict[str, str]) -> list[pd.DataFrame]:
    warnings.filterwarnings("ignore", module="openpyxl")
    iso3 = re.search(r"_([A-Z]{3})_", path.name).group(1)
    out = []

    pts = jmp.read_data_summary(path, services=("w", "s", "h", "m"))
    out.append(pd.DataFrame({
        "record_type": "survey_point", "source_sheet": "Data Summary", "iso3": pts["iso3"], "year": pts["year"],
        "service": pts["service"].map(SERVICE_OF), "variable": pts["var"], "variable_label": (pts["service"] + "_" + pts["var"]).map(ds_labels),
        "area": pts["area"].map(AREAS), "value": pts["value"], "value_unit": "pct", "survey_id": pts["source"],
        "source_type": pts["source_type"].map(lambda v: jmp.key_translations(path).get(v, v)),
        "used_in_estimates": pts["used"]}))

    for sheet, service in SHEET_SERVICE.items():
        rows = jmp.read_survey_sheet(path, sheet)
        flags = rows["section"].eq("Data used for estimates")  # a few cells read 'NO', 'YEs'
        rows.loc[flags, "value_text"] = rows.loc[flags, "value_text"].str.capitalize()
        common = {"source_sheet": sheet, "service": service, "iso3": rows["iso3"], "survey_id": rows["survey"],
                  "source_type": rows["source_type"], "survey_title": rows["survey_title"],
                  "year": pd.to_numeric(rows["survey"].str.extract(r"_(\d{4})")[0]), "area": rows["area"].map(AREAS),
                  "value": rows["value"], "value_text": rows["value_text"], "section": rows["section"]}
        labelled = rows["section"].eq("Classification") & rows["label"].notna()
        detail = pd.DataFrame({"record_type": np.where(labelled, "survey_label", "survey_detail"), **common,
                               "variable_label": rows["category"], "label": rows["label"], "jmp_level1": rows["group"],
                               "jmp_level2": rows["category"],
                               "value_unit": np.select([rows["group"].eq("Ratios") & rows["section"].eq("Calculations"),
                                                        rows["value"].notna()], ["ratio", "pct"], None)})
        if service in ("water", "sanitation"):
            # labelled rows come from read_label_crosswalk, which resolves the ownership sub-rows and harmonised ids
            detail = detail[~labelled]
            cw = jmp.read_label_crosswalk(path, sheet=sheet)
            cw["harmonised_id"] = [crosswalk.harmonise_category(service, a, b, c)
                                   for a, b, c in zip(cw["jmp_level1"], cw["jmp_level2"], cw["label"])]
            meta = rows.drop_duplicates("survey").set_index("survey")[["source_type", "survey_title"]]
            cw = cw.join(meta, on="survey")
            ids = ["iso3", "survey", "source_type", "survey_title", "label", "jmp_level1", "jmp_level2", "ownership", "harmonised_id"]
            long = cw.melt(id_vars=ids, value_vars=["urban", "rural", "total"], var_name="area", value_name="value")
            has_value = long["value"].notna()
            empty = long[~has_value].drop_duplicates(ids)
            empty = empty[~empty.set_index(ids).index.isin(long.loc[has_value].set_index(ids).index)].assign(area=None)
            long = pd.concat([long[has_value], empty], ignore_index=True).rename(columns={"survey": "survey_id"})
            long = long.assign(record_type="survey_label", source_sheet=sheet, service=service, section="Classification",
                               variable_label=long["jmp_level2"],
                               year=pd.to_numeric(long["survey_id"].str.extract(r"_(\d{4})")[0]),
                               value_unit=np.where(long["value"].notna(), "pct", None))
            out.append(long)
        out.append(detail)

    ww = jmp.read_wastewater(path)
    if len(ww):
        out.append(pd.DataFrame({"record_type": "wastewater_point", "source_sheet": "Wastewater Data", "iso3": ww["iso3"],
                                 "year": ww["year"], "service": "wastewater", "variable_label": ww["indicator"],
                                 "label": ww["label"], "survey_id": ww["source"], "area": ww["setting"].str.lower(),
                                 "value": ww["value"], "value_text": ww["value_text"],
                                 "value_unit": np.where(ww["value"].notna(), "pct", None)}))

    est = jmp.read_country_estimates(path).drop(columns=["country", "residence"])
    est = est.melt(id_vars=["iso3", "year", "area"], var_name="variable", value_name="value").dropna(subset=["value"])
    is_pop = est["variable"].eq("pop")
    out.append(est.assign(record_type="country_file_estimate", source_sheet="Regressions", area=est["area"].map(AREAS),
                          service=est["variable"].str[:3].map({"wat": "water", "san": "sanitation", "hyg": "hygiene"}),
                          variable_label=est["variable"].map(labels),
                          value_unit=np.where(is_pop, "thousand_persons", "pct")))

    pop = jmp.read_country_population(path).melt(id_vars="year", var_name="variable", value_name="value").dropna(subset=["value"])
    pct = pop["variable"].eq("pct_urban")
    out.append(pop.assign(record_type="population_series", source_sheet="Population", iso3=iso3,
                          area=pop["variable"].where(~pct), variable=np.where(pct, "pct_urban", "population"),
                          value_unit=np.where(pct, "pct", "thousand_persons")))
    return [df.assign(source_file=path.name, geo_level="country") for df in out]


def inequality_records(path: Path) -> pd.DataFrame:
    df = jmp.read_inequalities(path)
    service = (df["var1"].str.lower().str.extract(r"(water|sanitation|toilet|hygiene|wash)")[0]
               .replace({"toilet": "sanitation", "wash": "hygiene"}))
    return pd.DataFrame({"record_type": "inequality_point", "source_file": path.name, "source_sheet": "data_summary",
                         "geo_level": "country", "iso3": df["iso3"], "year": df["year"], "service": service,
                         "variable": df["varname"], "variable_label": df["var1"].str.cat(df["var2"], sep=": ", na_rep=""),
                         "area": df["area"], "dimension": df["dimension"].astype("string").str.strip(" '"),
                         "value": df["value"], "value_unit": np.where(df["measure"].eq("n"), "count", "pct"),
                         "survey_id": df["data_source"]})


def summarise(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("record_type", observed=True)
    out = pd.DataFrame({"rows": g.size(), "countries": g["iso3"].nunique(), "regions": g["region"].nunique(),
                        "surveys": g["survey_id"].nunique(), "variables": g["variable"].nunique(),
                        "labels": g["label"].nunique(), "year_min": g["year"].min(), "year_max": g["year"].max(),
                        "source_sheets": g["source_sheet"].agg(lambda s: "; ".join(sorted(s.astype(str).unique())))})
    return out.reset_index()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pop = country_population()
    pop.to_parquet(OUT / "country_population.parquet", index=False)
    print("country_population", len(pop), "rows,", pop["iso3"].nunique(), "countries")

    wld, reg = sources.jmp_file("WLD"), sources.jmp_file("REG")
    labels = variable_labels(wld)
    frames = world_file_records(wld, "country", labels) + world_file_records(reg, "region", labels)
    files = sorted((paths.RAW / "jmp" / "country").glob("JMP_*_household.xlsx"))
    ds_labels = data_summary_labels(files[0])
    with ProcessPoolExecutor(max_workers=6) as ex:
        for f, res in zip(files, ex.map(country_file_records, files, [labels] * len(files), [ds_labels] * len(files))):
            frames += res
            print(f.name, sum(len(x) for x in res), flush=True)
    frames += [inequality_records(f) for f in sorted((paths.RAW / "jmp" / "inequalities").glob("*.xlsx"))]

    df = pd.concat(frames, ignore_index=True).reindex(columns=COLUMNS)
    df["year"] = pd.to_numeric(df["year"]).astype("Int16")
    df["value"] = pd.to_numeric(df["value"]).astype("float64")
    df["used_in_estimates"] = df["used_in_estimates"].astype("boolean")
    for c in COLUMNS:
        if c not in ("year", "value", "used_in_estimates", "value_text", "label"):
            df[c] = df[c].astype("string").astype("category")
    for c in ("value_text", "label"):
        df[c] = df[c].astype("string")
    df.to_parquet(OUT / "jmp_extract.parquet", index=False)
    summary = summarise(df)
    summary.to_csv(OUT / "jmp_extract_summary.csv", index=False)
    print(summary.to_string())


if __name__ == "__main__":
    main()
