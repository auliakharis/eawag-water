"""ThinkHazard! levels (GFDRR; World Bank Data Catalog 0060151, CC BY 4.0; 2021) per admin-1 region, as population
and point fields for the hazard layer.

ThinkHazard classifies hazard (very low, low, medium, high) per FAO GAUL 2015 unit, a unit taking the highest level
of its parts (a province is high if any of its districts is). The table has GAUL codes and names, no boundaries, so a
region of ours takes the level of the GAUL province of the same name (exact on normalised names: its OSM name or its
ISO 3166-2 name; then a strict fuzzy match; then its ISO parent's name, e.g. a district inside a province), else its
country's level (`pop_hz_fallback`: the people of those regions). Regions whose units were redrawn after 2015
(e.g. Kenya's counties, the DR Congo's provinces) fall back to the country.

Fields per hazard h: `pop_hz_<h>_<level>` (people; level hig, med, low, vlo, nd = no data or no table) and per access
point `n_hz_<h>_hig`, `n_hz_<h>_med`.
"""

import difflib
import logging
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd
import pycountry

log = logging.getLogger(__name__)
HAZARDS = {"fl": "River flood", "cf": "Coastal flood", "dg": "Water scarcity", "eh": "Extreme heat",
           "cy": "Cyclone", "ls": "Landslide"}  # fmt: skip
LEVELS = {"hig": "High", "med": "Medium", "low": "Low", "vlo": "Very low", "nd": "No data"}
_CODES = {"HIG": "hig", "MED": "med", "LOW": "low", "VLO": "vlo"}  # anything else (no-data): nd
_DROP = re.compile(
    r"\b(region|regional|province|provincia|state|governorate|county|district|prefecture|department|departement|"
    r"wilaya|municipality|city|capital|autonomous|of|la|le|du|de|des|el|al|ash|as|ad|an|ar|rest)\b"
)
_COMPASS = ("north", "south", "east", "west", "central", "upper", "lower")


def _fix(s) -> str:
    """The table's names are UTF-8 read as cp850 (Mambéré as Mamb├®r├®)."""
    try:
        return str(s).encode("cp850").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return str(s)


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", _DROP.sub(" ", re.sub(r"[-'`/()]", " ", s)))


def _alpha2(a3) -> str | None:
    try:
        return pycountry.countries.get(alpha_3=a3).alpha_2
    except (LookupError, AttributeError):
        return None


def _iso(code: str) -> tuple[list[str], str | None]:
    """ISO 3166-2 name and parent code of a region code (none for our own codes such as ML-r21400732)."""
    try:
        sub = pycountry.subdivisions.get(code=code)
    except (LookupError, KeyError):
        sub = None
    return ([sub.name], sub.parent_code) if sub else ([], None)


def _match(keys: list[str], names: dict[str, int]) -> tuple[str | None, int | None]:
    for k in keys:
        if k in names:
            return "exact", names[k]
    for k in keys:
        best = difflib.get_close_matches(k, list(names), n=1, cutoff=0.88)
        compass = {w for w in _COMPASS if w in k}
        if best and best[0][:3] == k[:3] and {w for w in _COMPASS if w in best[0]} == compass:
            return "fuzzy", names[best[0]]
    return None, None


def match(regions: pd.DataFrame, adm1: pd.DataFrame) -> pd.DataFrame:
    """Per region (iso, name, country): how (exact, fuzzy, parent_exact, parent_fuzzy, none) and the GAUL ADM1_CODE."""
    rows = []
    for c, g in regions.groupby("country", sort=False):
        cand = adm1[adm1.country == c]
        names = dict(zip(cand.ADM1_NAME.map(norm), cand.ADM1_CODE, strict=True))
        for iso, name in zip(g.iso, g["name"], strict=True):
            own, parent = _iso(iso)
            how, code = _match([k for k in dict.fromkeys([norm(name), *map(norm, own)]) if k], names)
            if how is None and parent:
                how, code = _match([k for k in map(norm, _iso(parent)[0]) if k], names)
                how = how and f"parent_{how}"
            rows.append((iso, how or "none", code))
    return pd.DataFrame(rows, columns=["iso", "how", "adm1_code"]).set_index("iso").reindex(regions.iso)


def levels(path: Path | None, regions: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Level per region row and hazard (columns HAZARDS; values LEVELS keys), whether it is the country's
    (column fallback), and a summary for regions.json."""
    out = pd.DataFrame({h: "nd" for h in HAZARDS} | {"fallback": True}, index=range(len(regions)))
    if path is None or not path.is_file():
        log.info("no ThinkHazard table: hazard layer without data")
        return out, {"file": None}
    adm0, adm1 = (pd.read_excel(path, sheet_name=s) for s in ("TH_ADM0", "TH_ADM1"))
    adm0["country"] = adm0.ISO3166_a3.map(_alpha2)
    adm1["country"] = adm1.ADM0_CODE.map(dict(zip(adm0.ADM0_CODE, adm0.country, strict=True)))
    adm1["ADM1_NAME"] = adm1.ADM1_NAME.map(_fix)
    m = match(regions, adm1)
    cols = [h.upper() for h in HAZARDS]
    by_adm1 = adm1.set_index("ADM1_CODE")[cols]
    by_country = adm0.dropna(subset=["country"]).drop_duplicates("country").set_index("country")[cols]
    own = by_adm1.reindex(m.adm1_code.to_numpy()).set_axis(range(len(regions)))
    nat = by_country.reindex(regions.country.to_numpy()).set_axis(range(len(regions)))
    use_own = m.adm1_code.notna().to_numpy()
    for h, col in zip(HAZARDS, cols, strict=True):
        raw = np.where(use_own, own[col].to_numpy(object), nat[col].to_numpy(object))
        out[h] = pd.Series(raw).map(_CODES).fillna("nd").to_numpy()
    out["fallback"] = ~use_own
    how = m.how.value_counts().to_dict()
    log.info("ThinkHazard: %d of %d regions matched to a GAUL province %s, the others take their country's level",
             int(use_own.sum()), len(regions), how)  # fmt: skip
    info = {"file": path.name, "matched": int(use_own.sum()), "regions": len(regions), "how": how,
            "fallback_countries": sorted(set(regions.country[~use_own]))}  # fmt: skip
    return out, info


def pop_fields(pop: np.ndarray, region: np.ndarray, lv: pd.DataFrame) -> dict[str, np.ndarray]:
    """People per unit by hazard level; region: the units' region rows."""
    f = {"pop_hz_fallback": pop * lv.fallback.to_numpy()[region]}
    for h in HAZARDS:
        level = lv[h].to_numpy()[region]
        f |= {f"pop_hz_{h}_{k}": pop * (level == k) for k in LEVELS}
    return f


def point_counts(points: pd.DataFrame, region: np.ndarray, lv: pd.DataFrame) -> pd.DataFrame:
    """Per kept record: access points in a high / medium hazard region; region: the records' region rows."""
    ap = (points.layer == "access_point").to_numpy()
    cols = {}
    for h in HAZARDS:
        level = lv[h].to_numpy()[region]
        cols |= {f"n_hz_{h}_{k}": (ap & (level == k)).astype(float) for k in ("hig", "med")}
    return pd.DataFrame(cols, index=points.index)
