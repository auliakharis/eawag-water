"""UN reference data: M49 regions (UNSD), household size and population (UN DESA Population Division)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .. import paths
from ..sources import M49_URL, UN_HH_SIZE_URL, WPP_TOTAL_POP_URL, fetch

# JMP 'master regions' for imputation = M49 level-2 groups: intermediate regions inside Sub-Saharan Africa
# and Latin America & the Caribbean, sub-regions elsewhere (22 groups, JMP methodology 2017 Table 10).
_SPLIT_SUBREGIONS = {"Sub-Saharan Africa", "Latin America and the Caribbean"}


def read_m49(path: Path | None = None) -> pd.DataFrame:
    path = Path(path) if path else fetch(M49_URL, paths.RAW / "un" / "m49_overview.html")
    df = pd.read_html(path, attrs={"id": "downloadTableEN"})[0]
    df = df.rename(columns={"ISO-alpha3 Code": "iso3", "ISO-alpha2 Code": "iso2", "M49 Code": "m49_code",
                            "Country or Area": "m49_name", "Region Name": "m49_region",
                            "Sub-region Name": "m49_subregion", "Intermediate Region Name": "m49_intermediate"})
    df["jmp_master_region"] = np.where(df["m49_subregion"].isin(_SPLIT_SUBREGIONS) & df["m49_intermediate"].notna(),
                                       df["m49_intermediate"], df["m49_subregion"])
    df.loc[df["m49_name"].eq("Namibia"), "iso2"] = "NA"  # read_html parses Namibia's 'NA' as missing
    return df[["iso3", "iso2", "m49_code", "m49_name", "m49_region", "m49_subregion", "m49_intermediate", "jmp_master_region"]].dropna(subset=["iso3"])


def read_wpp_population(path: Path | None = None, years: tuple[int, int] = (2000, 2024)) -> pd.DataFrame:
    """UN WPP 2024 total population, medium variant: iso3 (None for the world row), name, year, persons."""
    path = Path(path) if path else fetch(WPP_TOTAL_POP_URL, paths.RAW / "wpp" / "WPP2024_TotalPopulationBySex.csv.gz")
    cols = ["ISO3_code", "LocTypeName", "Location", "Variant", "Time", "PopTotal"]
    df = pd.read_csv(path, usecols=cols, encoding="utf-8-sig", low_memory=False)
    df = df[df["Variant"].eq("Medium") & df["Time"].between(*years) & df["LocTypeName"].isin(["Country/Area", "World"])]
    df = df.rename(columns={"ISO3_code": "iso3", "Location": "name", "Time": "year"})
    return df.assign(population=(df["PopTotal"] * 1000).round())[["iso3", "name", "year", "population"]].reset_index(drop=True)


def read_household_size(path: Path | None = None) -> pd.DataFrame:
    """All survey/census observations of average household size (members per household)."""
    path = Path(path) if path else fetch(UN_HH_SIZE_URL, paths.RAW / "un" / "UNDESA_PD_2026_hh-size-composition.xlsx")
    raw = pd.read_excel(path, sheet_name="HH size and composition 2026", header=4)
    df = raw.rename(columns={"ISO3 Code": "iso3", "Country and area": "name", "SDG region name": "sdg_region",
                             "Reference year": "year", "Data source category": "source_category",
                             "Data source detailed name": "source",
                             "Average household size (number of members)": "hh_size"})
    df["year"] = pd.to_numeric(df["year"], errors="coerce")
    df["hh_size"] = pd.to_numeric(df["hh_size"], errors="coerce")
    return df.dropna(subset=["iso3", "hh_size", "year"])[["iso3", "name", "sdg_region", "year", "source_category", "source", "hh_size"]]


def household_size_lookup(obs: pd.DataFrame, year: int = 2024, max_age: int = 15,
                          universe: pd.DataFrame | None = None) -> pd.DataFrame:
    """One average household size per country for `year`: the latest observation no older than
    `max_age` years; otherwise the median of the SDG region (latest observation per country).

    `universe` (columns iso3, sdg_region) adds countries without any observation, filled with their
    SDG-region median. Columns: iso3, hh_size, hh_size_year, hh_size_basis.
    """
    latest = (obs[obs["year"] <= year].sort_values("year").groupby("iso3").tail(1)
              .set_index("iso3")[["sdg_region", "year", "hh_size"]])
    fresh = latest[latest["year"] >= year - max_age]
    region_median = latest.groupby("sdg_region")["hh_size"].median()
    out = latest.rename(columns={"year": "hh_size_year"}).copy()
    out["hh_size_basis"] = "observed"
    stale = ~out.index.isin(fresh.index)
    out.loc[stale, "hh_size"] = out.loc[stale, "sdg_region"].map(region_median)
    out.loc[stale, "hh_size_basis"] = "sdg_region_median"
    out = out.reset_index()
    if universe is not None:
        extra = universe.loc[~universe["iso3"].isin(out["iso3"]), ["iso3", "sdg_region"]].drop_duplicates("iso3")
        extra = extra.assign(hh_size=extra["sdg_region"].map(region_median), hh_size_year=np.nan,
                             hh_size_basis="sdg_region_median")
        out = pd.concat([out, extra], ignore_index=True)
    return out[["iso3", "sdg_region", "hh_size", "hh_size_year", "hh_size_basis"]]
