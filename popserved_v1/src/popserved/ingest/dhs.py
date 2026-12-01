"""DHS Program API: sub-national survey estimates (used as sub-national patterns and for validation).

API docs: https://api.dhsprogram.com/ . Indicators used for the water ladder (population-weighted):
WS_SRCE_P_BAS (basic = at least basic), WS_SRCE_P_LTD, WS_SRCE_P_NIM, WS_SRCE_P_SRF.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path

import pandas as pd

from .. import paths, vocab
from ..sources import fetch

API = ("https://api.dhsprogram.com/rest/dhs/data?countryIds={cc}&indicatorIds={ind}"
       "&breakdown=subnational&surveyYearStart={start}&f=json&perpage=5000")
WATER_LADDER = {"WS_SRCE_P_BAS": "at_least_basic", "WS_SRCE_P_LTD": "limited",
                "WS_SRCE_P_NIM": "unimproved", "WS_SRCE_P_SRF": "surface_water"}
SANITATION_LADDER = {"WS_TLET_P_BAS": "at_least_basic", "WS_TLET_P_LTD": "limited"}


def subnational(dhs_cc: str, indicators: dict[str, str] = WATER_LADDER, start: int = 2010) -> pd.DataFrame:
    """Long table: survey_id, year, level (1 = region, 2 = sub-region nested via '..' labels),
    region, parent, rung, pct, denominator."""
    dest = paths.RAW / "dhs" / f"{dhs_cc}_{'_'.join(sorted(indicators))}_{start}.json"
    fetch(API.format(cc=dhs_cc, ind=",".join(indicators), start=start), dest)
    df = pd.DataFrame(json.loads(Path(dest).read_text())["Data"])
    df = df[df["CharacteristicCategory"].str.lower().str.contains("region")].copy()
    rows = []
    for (sid, ind), g in df.sort_values("CharacteristicOrder").groupby(["SurveyId", "IndicatorId"]):
        parent = None
        for _, r in g.iterrows():
            label = r["CharacteristicLabel"]
            nested = label.startswith("..")
            name = label.lstrip(".").strip()
            if not nested:
                parent = name
            rows.append({"survey_id": sid, "year": int(r["SurveyYear"]), "level": 2 if nested else 1,
                         "region": name, "parent": parent if nested else None,
                         "rung": indicators[ind], "pct": float(r["Value"]),
                         "denominator": r["DenominatorWeighted"]})
    return pd.DataFrame(rows)


def match_names(names: list[str], targets: list[str], cutoff: float = 0.75) -> dict[str, str | None]:
    """Map survey region names to boundary names (normalised exact match, then closest string)."""
    norm_t = {vocab.normalise_label(t).replace("-", " "): t for t in targets}
    out = {}
    for n in names:
        k = vocab.normalise_label(n).replace("-", " ")
        if k in norm_t:
            out[n] = norm_t[k]
            continue
        hit = difflib.get_close_matches(k, list(norm_t), n=1, cutoff=cutoff)
        if not hit:  # e.g. 'Tharaka-Nithi' vs 'Tharaka': prefix containment
            hit = [t for t in norm_t if k.startswith(t) or t.startswith(k)][:1]
        out[n] = norm_t[hit[0]] if hit else None
    return out


# Regional ladders used as sub-national patterns in the global run. The rung left out of each list is the
# residual (100 - listed rungs): sanitation 'unimproved', hygiene 'no_facility'.
PATTERN_INDICATORS = {
    "water": {"WS_SRCE_P_BAS": "at_least_basic", "WS_SRCE_P_LTD": "limited",
              "WS_SRCE_P_NIM": "unimproved", "WS_SRCE_P_SRF": "surface_water"},
    "sanitation": {"WS_TLET_P_BAS": "at_least_basic", "WS_TLET_P_LTD": "limited",
                   "WS_TLET_P_NFC": "open_defecation"},
    "hygiene": {"WS_HNDW_P_BAS": "basic", "WS_HNDW_P_LTD": "limited"},
}
RESIDUAL = {"sanitation": "unimproved", "hygiene": "no_facility"}
API_ROOT = "https://api.dhsprogram.com/rest/dhs"


def country_codes() -> dict[str, str]:
    """ISO3 -> DHS two-letter country code."""
    dest = fetch(f"{API_ROOT}/countries?f=json&returnFields=DHS_CountryCode,ISO3_CountryCode",
                 paths.RAW / "dhs" / "countries.json")
    return {r["ISO3_CountryCode"]: r["DHS_CountryCode"] for r in json.loads(Path(dest).read_text())["Data"]
            if r.get("ISO3_CountryCode")}


def _pages(url: str, dest: Path) -> list[dict]:
    """All records of a paged DHS API query (each page cached as its own file)."""
    rows, page, total = [], 1, 1
    while page <= total:
        p = fetch(f"{url}&page={page}", dest.with_name(f"{dest.stem}_p{page}.json"))
        d = json.loads(Path(p).read_text())
        rows += d["Data"]
        total = int(d.get("TotalPages", 1))
        page += 1
    return rows


def survey_pattern(iso3: str, start: int = 2010) -> dict | None:
    """Regional WASH ladders and region polygons from the latest DHS survey since `start`.

    Picks the latest survey with a regional water ladder (DHS before other survey types in the same
    year) and, within it, the finest region level with polygons for every region. Region ids are the
    DHS RegionId, so values and polygons join without any name matching.

    Returns None when the country has no usable survey, else {survey_id, year, level (2 = sub-regions), zones,
    patterns} with zones = [(region_id, shapely geometry)] and patterns = {service: DataFrame indexed by
    region_id with one column per rung, in %}.
    """
    from shapely import wkt

    cc = country_codes().get(iso3.upper())
    if cc is None:
        return None
    inds = {k: v for m in PATTERN_INDICATORS.values() for k, v in m.items()}
    url = (f"{API_ROOT}/data?countryIds={cc}&indicatorIds={','.join(inds)}&breakdown=subnational"
           f"&surveyYearStart={start}&f=json&perpage=5000")
    df = pd.DataFrame(_pages(url, paths.RAW / "dhs" / "global" / f"{cc}_wash_{start}.json"))
    if df.empty:
        return None
    df = df[df["CharacteristicCategory"].str.lower().str.contains("region") & df["IsTotal"].astype(str).eq("0")]
    df = df.assign(value=pd.to_numeric(df["Value"], errors="coerce"), year=df["SurveyYear"].astype(int),
                   nested=df["CharacteristicLabel"].str.startswith(".."))
    water = df[df["IndicatorId"].isin(PATTERN_INDICATORS["water"])]
    n_ok = water.groupby(["SurveyId", "RegionId"])["value"].count().eq(len(PATTERN_INDICATORS["water"]))
    surveys = (water.groupby("SurveyId").agg(year=("year", "first"), type=("SurveyType", "first"))
               .assign(n=n_ok.groupby(level=0).sum()))
    surveys = surveys[surveys["n"] >= 2].assign(is_dhs=lambda s: s["type"].eq("DHS"))
    for sid in surveys.sort_values(["year", "is_dhs"], ascending=False).index:
        geo = _pages(f"{API_ROOT}/geometry?surveyIds={sid}&f=json&perpage=500",
                     paths.RAW / "dhs" / "global" / f"geometry_{sid}.json")
        polys = {r["RegionID"]: r["Coordinates"] for r in geo if r.get("Coordinates")}
        # region hierarchy from '..'-nested labels: finest partition = children where a region has any
        w = water[water["SurveyId"] == sid].drop_duplicates("RegionId").sort_values("CharacteristicOrder",
                                                                                     key=lambda s: s.astype(int))
        parent, children, top = None, {}, []
        for rid, nested in zip(w["RegionId"], w["nested"]):
            if nested and parent:
                children.setdefault(parent, []).append(rid)
            else:
                parent = rid
                top.append(rid)
        fine = [c for t in top for c in children.get(t, [t])]
        for level, regions in ((2, fine), (1, top)):
            regions = [r for r in regions if n_ok.get((sid, r), False)]
            if level == 2 and not children or len(regions) < 2 or any(r not in polys for r in regions):
                continue
            sub = df[(df["SurveyId"] == sid) & df["RegionId"].isin(regions)]
            patterns = {}
            for service, m in PATTERN_INDICATORS.items():
                p = (sub[sub["IndicatorId"].isin(m)].pivot_table(index="RegionId", columns="IndicatorId", values="value")
                     .rename(columns=m).reindex(index=regions, columns=list(m.values())))
                if p.isna().all().all():
                    continue
                if service == "water":  # DHS 'unimproved' includes surface water (MDG convention)
                    p["unimproved"] = (p["unimproved"] - p["surface_water"]).clip(lower=0)
                if service in RESIDUAL:
                    p[RESIDUAL[service]] = (100 - p.sum(axis=1, min_count=len(m))).clip(lower=0)
                patterns[service] = p.dropna()
            year = int(surveys.loc[sid, "year"])
            return {"survey_id": sid, "year": year, "level": level, "patterns": patterns,
                    "zones": [(r, wkt.loads(polys[r]).buffer(0)) for r in regions]}
    return None


def to_water_ladder(df: pd.DataFrame) -> pd.DataFrame:
    """DHS 'unimproved' (WS_SRCE_P_NIM) includes surface water (MDG convention); JMP ladder excludes it."""
    w = df.pivot_table(index=["survey_id", "year", "level", "region", "parent"], columns="rung",
                       values="pct", dropna=False).reset_index()
    if {"unimproved", "surface_water"} <= set(w.columns):
        w["unimproved"] = (w["unimproved"] - w["surface_water"]).clip(lower=0)
    return w.dropna(subset=["at_least_basic"])
