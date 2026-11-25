"""WHO/UNICEF JMP 2025 household drinking-water estimates (the WASH country file, sheet `wat`): per country the latest
year with an estimate, urban (u), rural (r) and total (t), in % of the population.

JMP columns (`wat_<indicator>_<u|r|t>`): `basal` at least basic (improved, <= 30 min round trip incl. queuing), `lim`
limited (improved, longer), `unimp` unimproved, `ns` surface water (the four add up to 100); `imp_prem` improved and
accessible on premises (piped into dwelling or yard, own well), `pip` piped (incl. public taps), `sm` safely managed.
`prop_u`: urban share of the population (national definitions, UN WUP), `pop_t`: population (thousands). -999 or
empty: no estimate.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pycountry

INDICATORS = ("basal", "lim", "unimp", "ns", "imp_prem", "pip", "sm")
LADDER = ("basal", "lim", "unimp", "ns")  # adds up to 100
SHEET = "wat"


def iso2(iso3: pd.Series) -> pd.Series:
    """ISO 3166-1 alpha-2 of alpha-3 codes (None for codes pycountry lacks, e.g. XKX)."""
    lookup = {c.alpha_3: c.alpha_2 for c in pycountry.countries}
    return iso3.map(lookup)


def latest(df: pd.DataFrame) -> pd.DataFrame:
    """Per country (index: ISO2) the latest year with an at-least-basic estimate: year, pop_t, prop_u and
    <indicator>_<u|r|t> (%, NaN: no estimate)."""
    cols = [f"wat_{i}_{k}" for i in INDICATORS for k in "urt"]
    out = df.reindex(columns=["iso3", "year", "pop_t", "prop_u", *cols])
    for c in ["pop_t", "prop_u", *cols]:
        out[c] = pd.to_numeric(out[c], errors="coerce").where(lambda v: v != -999)
    out = out.dropna(subset=["iso3", "wat_basal_t"])
    out = out.loc[out.groupby("iso3").year.idxmax()]
    out["country"] = iso2(out.iso3)
    out = out.dropna(subset=["country"]).set_index("country").sort_index()
    out.columns = [c.removeprefix("wat_") for c in out.columns]
    out["year"] = out.year.astype(int)
    return out


def read(path: Path) -> pd.DataFrame:
    return latest(pd.read_excel(path, sheet_name=SHEET, engine="openpyxl"))


def total_only(jmp: pd.DataFrame, indicator: str) -> list[str]:
    """Countries with a national value but no urban / rural split of the indicator (e.g. LY, SC, SH)."""
    t, u, r = (jmp[f"{indicator}_{k}"] for k in "tur")
    return sorted(jmp.index[t.notna() & (u.isna() | r.isna())])


def national(jmp: pd.DataFrame, country: np.ndarray, indicator: str) -> np.ndarray:
    """Share (0-1) of the indicator of each cell's country, national value (NaN: no JMP estimate). JMP's urban /
    rural follow national definitions, which no grid reproduces: within a country the share is not located."""
    return jmp[f"{indicator}_t"].reindex(country).to_numpy(float) / 100


def people(jmp: pd.DataFrame, indicators) -> pd.DataFrame:
    """Per country, JMP's own population and people per indicator: jmp_pop, jmp_<i> (total), jmp_pop_u, jmp_<i>_u
    (urban), jmp_pop_r, jmp_<i>_r (rural, national definitions), so several countries add up weighted by JMP's
    populations. Urban / rural only where JMP splits at least basic (else 0)."""
    pop = jmp.pop_t * 1000
    parts = {"": pop, "_u": pop * jmp.prop_u / 100, "_r": pop * (1 - jmp.prop_u / 100)}
    out = {}
    for k, p in parts.items():
        split = jmp.basal_u.notna() & jmp.basal_r.notna() if k else jmp.basal_t.notna()
        col = "t" if not k else k[1]
        out[f"jmp_pop{k}"] = p.where(split, 0)
        for i in indicators:
            out[f"jmp_{i}{k}"] = (p * jmp[f"{i}_{col}"] / 100).where(split, 0)
            if i == "lim":  # walking comparison: population of countries with a limited-service estimate
                out[f"jmp_lim_pop{k}"] = p.where(split & jmp[f"lim_{col}"].notna(), 0)
    return pd.DataFrame(out).fillna(0)
