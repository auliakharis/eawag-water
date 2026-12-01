"""Readers for WHO/UNICEF JMP household files (release 2025, estimates 2000-2024).

File types (download with popserved.sources.jmp_file):
  WLD  world file   - one row per country x year, unformatted tabs `wat`, `san`, `hyg` (percentages)
  REG  regions file - same layout per region (SDG, WHO, UNICEF, income ... groupings and World)
  ISO3 country file - `Data Summary` (survey/census data points), `Water Data` / `Sanitation Data`
                      (per-survey classification of original response labels), `Regressions` (estimates)
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .. import paths

SERVICES = {"wat": "water", "san": "sanitation", "hyg": "hygiene"}
META_COLS = ["iso3", "name", "year", "pop_t", "prop_u", "region_sdg", "region_who", "region_unicef_programme",
             "region_income", "region_ldc", "region_lldc", "region_sids", "region_fragileoecdany"]


@lru_cache(maxsize=4)
def key_translations(path: Path) -> dict[str, str]:
    """Country workbook interface text -> English, from the hidden 'Key' sheet (COL, MEX, PER are in Spanish, SEN in French).

    The survey's own wording (the 'Original denomination' column) is not interface text and stays as published.
    """
    raw = pd.read_excel(path, sheet_name="Key", header=None, usecols=range(7))
    clean = raw.map(lambda v: " ".join(v.split()) if isinstance(v, str) else None)
    english = set(clean[0].dropna())
    return {v: row[0] for _, row in clean.iterrows() if row[0] for v in row[1:] if v and v not in english}


def _english(v, tr: dict[str, str]):
    return tr.get(" ".join(v.split()), v.strip()) if isinstance(v, str) else v


def _to_num(s: pd.Series) -> pd.Series:
    """JMP unformatted tabs mix floats with '', '-', '<1', '>99' strings; keep numbers only."""
    return pd.to_numeric(s.replace({"": np.nan, "-": np.nan}), errors="coerce")


def read_estimates(path: Path, *, level: str = "country", cache: bool = True) -> pd.DataFrame:
    """Wide table of JMP estimates (one row per unit x year) merging the wat/san/hyg tabs.

    level='country' for the WLD file (key iso3), 'region' for the REG file (key region).
    Values are percentages of the area population; pop_t is thousands; prop_u is % urban.
    """
    path = Path(path)
    cache_path = paths.INTERIM / f"{path.stem}.parquet"
    if cache and cache_path.exists() and cache_path.stat().st_mtime >= path.stat().st_mtime:
        return pd.read_parquet(cache_path)

    key = "iso3" if level == "country" else "region"
    frames = []
    for tab in SERVICES:
        df = pd.read_excel(path, sheet_name=tab)
        df = df.drop(columns=[c for c in df.columns if c in ("blank", "name2", "year2", "region2", "sl", "latestyear")
                              or str(c).startswith("name_")])
        value_cols = [c for c in df.columns if re.match(rf"^(arc_)?{tab}_", str(c)) or str(c).startswith(f"{tab}_arc")]
        for c in value_cols + ["pop_t", "prop_u"]:
            df[c] = _to_num(df[c])
        if level == "region":
            df = df.rename(columns={"region": "region"})
        keep = [c for c in df.columns if c in META_COLS or c in (key, "year", "region")] + value_cols
        frames.append(df[keep])
    join_on = [key, "year"]
    # metadata (name, population, groupings) may be present in only some tabs for a given row
    meta_cols = [c for c in frames[0].columns if c in META_COLS and c not in join_on]
    meta = (pd.concat([f[[c for c in join_on + meta_cols if c in f]] for f in frames])
              .groupby(join_on, as_index=False).first())
    out = meta
    for f in frames:
        values = [c for c in f.columns if c not in meta_cols and c not in out.columns]
        out = out.merge(f[join_on + values], on=join_on, how="outer")
    out["year"] = out["year"].astype(int)
    out = out.sort_values(join_on).reset_index(drop=True)
    if cache:
        paths.INTERIM.mkdir(parents=True, exist_ok=True)
        out.to_parquet(cache_path, index=False)
    return out


# --------------------------------------------------------------------------- country files

_BRACKET = re.compile(r"^\[\s*(-?[\d.]+)\s*\]$")


def _parse_point(v) -> tuple[float, bool] | None:
    """Data Summary cell -> (value, used). '[88]' = value not used in the estimates; '#N/A' -> None."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (int, float, np.number)):
        return float(v), True
    s = str(v).strip()
    m = _BRACKET.match(s)
    if m:
        return float(m.group(1)), False
    try:
        return float(s), True
    except ValueError:
        return None


def read_data_summary(path: Path, services: tuple[str, ...] = ("w", "s", "h")) -> pd.DataFrame:
    """Long table of national data points from a JMP country file.

    Columns: iso3, source, source_type, year, service (w/s/h/m), var (e.g. 'imp', '30min'), area (t/u/r),
    value (percent), used (bool: JMP used the point for its estimates).
    """
    iso3 = re.search(r"_([A-Z]{3})_", Path(path).name).group(1)
    raw = pd.read_excel(path, sheet_name="Data Summary", header=None)
    hdr = raw.iloc[4].tolist()
    body = raw.iloc[5:]
    records = []
    # water + sanitation share source/type/year in cols 0-2; hygiene and menstrual health have their own columns
    blocks = {"w": ("source", "type", "year"), "s": ("source", "type", "year"),
              "h": ("h_source", "h_type", "h_year"), "m": ("m_source", "m_type", "m_year")}
    col_of = {h: i for i, h in enumerate(hdr) if isinstance(h, str)}
    for svc, (src_c, typ_c, yr_c) in blocks.items():
        if svc not in services or src_c not in col_of:
            continue
        var_cols = [(i, h) for i, h in enumerate(hdr)
                    if isinstance(h, str) and re.match(rf"^{svc}_[a-z0-9_]+_[tur]$", h) and not h.startswith("used_")]
        for _, row in body.iterrows():
            src = row.iloc[col_of[src_c]]
            yr = row.iloc[col_of[yr_c]]
            if not isinstance(src, str) or pd.isna(yr):
                continue
            for i, h in var_cols:
                parsed = _parse_point(row.iloc[i])
                if parsed is None:
                    continue
                var, area = h[len(svc) + 1:-2], h[-1]
                records.append((iso3, src, row.iloc[col_of[typ_c]], int(yr), svc, var, area, parsed[0], parsed[1]))
    return pd.DataFrame(records, columns=["iso3", "source", "source_type", "year", "service", "var", "area", "value", "used"])


def read_country_estimates(path: Path) -> pd.DataFrame:
    """JMP's own estimates for one country ('Regressions' tab, lower table), one row per year x residence."""
    raw = pd.read_excel(path, sheet_name="Regressions", header=None)
    start = raw.index[raw.iloc[:, 0].astype(str).str.startswith("Estimates (based on")][0]
    hdr = raw.iloc[start + 1].tolist()
    df = raw.iloc[start + 2:].copy()
    df.columns = [str(h) if isinstance(h, str) else f"col{i}" for i, h in enumerate(hdr)]
    df = df[df["country"].notna() & df["year"].notna()]
    df = df.rename(columns=lambda c: c.rstrip("_"))
    df["area"] = df["residence"].map({"Total": "t", "Urban": "u", "Rural": "r"})
    num = [c for c in df.columns if c not in ("country", "residence", "area")]
    df[num] = df[num].apply(_to_num)
    df["year"] = df["year"].astype(int)
    df.insert(0, "iso3", re.search(r"_([A-Z]{3})_", Path(path).name).group(1))
    return df.drop(columns=[c for c in df.columns if c.startswith("col")]).reset_index(drop=True)


def read_country_population(path: Path) -> pd.DataFrame:
    """Population tab: year, urban, rural, total (thousands), pct_urban (UN WPP 2024 / WUP 2018)."""
    raw = pd.read_excel(path, sheet_name="Population", header=None)
    tr = key_translations(path)
    hits = [(r, c) for c in raw.columns for r in raw.index[raw[c].map(lambda v: _english(v, tr)).eq("Year")]]
    if not hits:
        raise ValueError(f"no 'Year' header in Population tab of {path}")
    hdr_row, col = hits[0]
    df = raw.iloc[hdr_row + 1:, col:col + 5]
    df.columns = ["year", "urban", "rural", "total", "pct_urban"]
    df = df[pd.to_numeric(df["year"], errors="coerce").notna()].astype(float)
    df["year"] = df["year"].astype(int)
    return df.reset_index(drop=True)


def read_label_crosswalk(path: Path, sheet: str = "Water Data") -> pd.DataFrame:
    """Original survey response labels and the JMP category each was classified to, for every survey.

    Each survey occupies a 6-column block [denomination, classification, category, urban, rural, total]
    whose first cell on row 2 holds the survey id (e.g. KEN_2022_DHS). Within the block, the section
    starting at 'Original denomination' lists, per JMP category, the survey label(s) mapped to it.
    """
    iso3 = re.search(r"_([A-Z]{3})_", Path(path).name).group(1)
    raw = pd.read_excel(path, sheet_name=sheet, header=None)
    tr = key_translations(path)
    ids = raw.iloc[1]
    out = []
    for c, sid in ids.items():
        if not (isinstance(sid, str) and re.match(rf"^{iso3}_\d{{4}}", sid)):
            continue
        block = raw.iloc[:, c:c + 6]
        col0 = block.iloc[:, 0].map(lambda v: _english(v, tr))
        starts = col0.index[col0.eq("Original denomination")]
        if len(starts) == 0:
            continue
        level1 = parent = None
        for r in range(starts[0] + 1, len(block)):
            denom, cls, cat = block.iat[r, 0], _english(block.iat[r, 1], tr), _english(block.iat[r, 2], tr)
            if isinstance(cls, str) and cls.strip():
                if cls.strip() == "Total":
                    break
                level1, parent = cls.strip(), None
            cat = cat.strip() if isinstance(cat, str) and cat.strip() not in ("#N/A", "") else None
            # 'Private' / 'Public' (and 'Other' under Ground water) are ownership sub-rows of the preceding category
            is_sub = cat in ("Private", "Public") or (cat == "Other" and level1 == "Ground water" and parent)
            if cat and not is_sub:
                parent = cat
            if isinstance(denom, str) and denom.strip() and _english(denom, tr) != "Calculations":
                level2, sub = (parent, cat) if is_sub else (cat, None)
                vals = pd.to_numeric(pd.Series([block.iat[r, 3], block.iat[r, 4], block.iat[r, 5]]), errors="coerce")
                out.append((iso3, sid, denom.strip(), level1, level2, sub, *vals.tolist()))
    return pd.DataFrame(out, columns=["iso3", "survey", "label", "jmp_level1", "jmp_level2", "ownership",
                                      "urban", "rural", "total"])


def _value_or_text(v) -> tuple[float | None, str | None]:
    """Sheet cell -> (number, None) or (None, text); blanks and the placeholders '-', '#N/A' -> (None, None)."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None, None
    if isinstance(v, (int, float, np.number)):
        return float(v), None
    s = str(v).strip()
    if s in ("", "-", "#N/A"):
        return None, None
    try:
        return float(s), None
    except ValueError:
        return None, s


_SURVEY_HEADINGS = {"Facility type estimates", "Service level estimate", "Data used for estimates",
                    "Menstrual health indicators"}


def read_survey_sheet(path: Path, sheet: str) -> pd.DataFrame:
    """Every value of a per-survey sheet ('Water/Sanitation/Hygiene/Menstrual Health Data'), one row per value.

    Same 6-column survey blocks as read_label_crosswalk, walked to the end of the sheet. section is the block
    part ('Facility type estimates', 'Data used for estimates', 'Classification', 'Calculations', 'Notes'...),
    group the running classification heading, category the row's own heading, label the survey's own wording.
    """
    iso3 = re.search(r"_([A-Z]{3})_", Path(path).name).group(1)
    raw = pd.read_excel(path, sheet_name=sheet, header=None)
    tr = key_translations(path)
    out = []
    for c, sid in raw.iloc[1].items():
        if not (isinstance(sid, str) and re.match(rf"^{iso3}_\d{{4}}", sid)):
            continue
        block = raw.iloc[:, c:c + 6]
        stype = _english(_value_or_text(block.iat[2, 0])[1], tr)
        title = _value_or_text(block.iat[2, 2])[1] or _value_or_text(block.iat[1, 2])[1]
        section = group = None
        for r in range(4, len(block)):
            denom, b, cat = _value_or_text(block.iat[r, 0])[1], *(_english(_value_or_text(block.iat[r, i])[1], tr) for i in (1, 2))
            a = _english(denom, tr)
            if a == "Notes":
                if b:
                    out.append((iso3, sid, stype, title, sheet, "Notes", None, None, None, None, None, b))
                continue
            if a in ("Original denomination", "Calculations"):
                section, group = {"Original denomination": "Classification"}.get(a, a), None
                continue
            if section not in ("Classification", "Calculations") and b in _SURVEY_HEADINGS:
                section, group = b, None
                continue
            if section == "Classification":
                group, label = b if b and b != "Total" else group, denom
            elif section == "Calculations":
                group, label = a or group, None
            else:
                label = None
            category = cat or b
            cells = [(area, *_value_or_text(block.iat[r, 3 + i])) for i, area in enumerate("urt")]
            cells = [x for x in cells if x[1] is not None or x[2] is not None]
            for area, value, text in cells or ([(None, None, None)] if label else []):
                out.append((iso3, sid, stype, title, sheet, section, group, category, label, area, value, _english(text, tr)))
    return pd.DataFrame(out, columns=["iso3", "survey", "source_type", "survey_title", "sheet", "section", "group",
                                      "category", "label", "area", "value", "value_text"])


def read_wastewater(path: Path) -> pd.DataFrame:
    """'Wastewater Data' sheet: one row per value of the source x year x indicator matrix."""
    iso3 = re.search(r"_([A-Z]{3})_", Path(path).name).group(1)
    raw = pd.read_excel(path, sheet_name="Wastewater Data", header=None)
    tr = key_translations(path)
    hits = raw.index[raw.iloc[:, 1].map(lambda v: _english(v, tr)).eq("Year")]
    out = []
    if len(hits):
        top = hits[0]
        years = pd.to_numeric(raw.iloc[top], errors="coerce")
        for c in raw.columns[2:]:
            if pd.isna(years[c]):
                continue
            source, setting = _value_or_text(raw.iat[top - 2, c])[1], _english(_value_or_text(raw.iat[top - 1, c])[1], tr)
            for r in range(top + 1, len(raw)):
                value, text = _value_or_text(raw.iat[r, c])
                if value is None and text is None:
                    continue
                out.append((iso3, source, setting, int(years[c]), _english(_value_or_text(raw.iat[r, 1])[1], tr),
                            _value_or_text(raw.iat[r, 0])[1], value, text))
    return pd.DataFrame(out, columns=["iso3", "source", "setting", "year", "indicator", "label", "value", "value_text"])


def read_inequalities(path: Path) -> pd.DataFrame:
    """'data_summary' sheet of a JMP inequalities file, long: one row per survey x indicator x area x group.

    dimension is the wealth quintile (q1-q5) or the region name; measure is 'pct' or the sample size 'n'.
    """
    raw = pd.read_excel(path, sheet_name="data_summary")
    id_cols = ["iso3", "year", "data_source", "var1", "var2", "varname"]
    out = []
    for col in raw.columns:
        m = re.match(r"^(n_)?(total|urban|rural|region)_(q\d|\d+)$", col)
        if not m:
            continue
        rows = raw.loc[raw[col].notna(), id_cols].assign(area=m[2] if m[2] != "region" else "total",
                                                         measure="n" if m[1] else "pct", value=raw[col])
        names = raw[f"region_{m[3]}_name"] if m[2] == "region" else m[3]
        out.append(rows.assign(dimension=names))
    return pd.concat(out, ignore_index=True)


def population_from_estimates(estimates: pd.DataFrame, iso3: str) -> pd.DataFrame:
    """year, total (thousands), pct_urban for one country from the world-file estimates table."""
    p = estimates.loc[estimates["iso3"] == iso3, ["year", "pop_t", "prop_u"]]
    return p.rename(columns={"pop_t": "total", "prop_u": "pct_urban"}).reset_index(drop=True)
