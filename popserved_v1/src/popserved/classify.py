"""Household-level classification of JMP core-question responses into service ladders, and
survey-level data points in the schema used by jmp_rules.

Inputs are harmonised: the source/facility columns hold harmonised ids (water_sources.yaml /
sanitation_facilities.yaml). Use `harmonise_codes` for JMP core-question codes or vocab.match_label
for free-text labels from other questionnaires.

Water criteria per household (JMP core questions 2018, W1-W6; methodology 2017 section 2.3):
  improved       source type improved by design
  on_premises    piped into dwelling/yard; or W3 = in own dwelling / yard; or W4 = 0 (members do not collect)
  within_30min   on premises or W4 <= 30 minutes round trip
  available      W5 = 2 (no shortage in the last month)
  quality        W6 E. coli count = 0 per 100 mL (sub-sample only)
Packaged water: improved; accessibility is assessed on the secondary source (W2) when recorded.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import vocab

DK_MINUTES = 998


def harmonise_codes(codes: pd.Series, kind: str = "water") -> pd.Series:
    """JMP 2018 core-question codes (W1/W2 or S1) -> harmonised ids."""
    return pd.to_numeric(codes, errors="coerce").map(vocab.cq_codes(kind))


def classify_water(df: pd.DataFrame, source: str = "source", secondary: str = "secondary_source",
                   location: str = "W3", minutes: str = "W4", sufficient: str = "W5", ecoli: str = "W6") -> pd.DataFrame:
    """Add improved / piped / on_premises / within_30min / available / free_from_contamination / rung.

    `rung` is the highest ladder rung that can be determined: 'safely_managed' only when all three
    safely-managed criteria are observed, otherwise 'basic' for an improved source within 30 minutes
    (sm_determined=False tells you safely managed could not be assessed).
    """
    ws = vocab.water_sources()
    out = df.copy()
    src = out[source]
    improved = src.map(ws["improved"])
    out["improved"] = improved.where(src.isin(ws.index) & src.ne("dk_missing"))
    out["piped"] = src.map(ws["piped"])
    loc_rule = src.map(ws["location"])
    sec = out[secondary] if secondary in out else pd.Series(np.nan, index=out.index, dtype=object)
    use_sec = loc_rule.eq("secondary") & sec.notna()  # packaged water: accessibility of the W2 source
    acc_rule = src.where(~use_sec, sec).map(ws["location"])

    w3 = pd.to_numeric(out.get(location), errors="coerce") if location in out else pd.Series(np.nan, index=out.index)
    w4 = pd.to_numeric(out.get(minutes), errors="coerce") if minutes in out else pd.Series(np.nan, index=out.index)
    w4 = w4.where(w4 != DK_MINUTES)
    on_prem = (acc_rule.eq("on_premises") | w3.isin([1, 2]) | w4.eq(0))
    known_off = acc_rule.eq("off_premises") | w3.eq(3) | (w4 > 0)
    out["on_premises"] = np.where(on_prem, True, np.where(known_off, False, np.nan))
    within = on_prem | (w4 <= 30)
    known = on_prem | w4.notna()
    out["within_30min"] = np.where(known, within, np.nan)

    w5 = pd.to_numeric(out.get(sufficient), errors="coerce") if sufficient in out else pd.Series(np.nan, index=out.index)
    out["available"] = np.where(w5.eq(2), True, np.where(w5.eq(1), False, np.nan))
    w6 = pd.to_numeric(out.get(ecoli), errors="coerce") if ecoli in out else pd.Series(np.nan, index=out.index)
    w6 = w6.where(w6 != DK_MINUTES)
    out["free_from_contamination"] = np.where(w6.eq(0), True, np.where(w6 > 0, False, np.nan))

    rung = np.full(len(out), None, dtype=object)
    rung[src.eq("surface_water").to_numpy()] = "surface_water"
    rung[(improved.eq(False) & src.ne("surface_water") & src.ne("dk_missing")).to_numpy()] = "unimproved"
    imp = improved.eq(True).to_numpy()
    w30 = pd.Series(out["within_30min"]).to_numpy(dtype=float)
    rung[imp & (w30 == 0)] = "limited"
    rung[imp & (w30 == 1)] = "basic"
    crit = out[["on_premises", "available", "free_from_contamination"]].astype(float).to_numpy()
    sm_known = ~np.isnan(crit).any(axis=1)
    sm = sm_known & (crit == 1).all(axis=1)
    rung[imp & (w30 == 1) & sm] = "safely_managed"
    out["rung"] = rung
    out["sm_determined"] = imp & sm_known
    return out


def classify_sanitation(df: pd.DataFrame, facility: str = "facility", shared: str = "S2",
                        emptied: str = "S4", disposal: str = "S5") -> pd.DataFrame:
    """Add improved / shared / onsite / safely_disposed / rung (up to 'basic'; safely managed for
    sewer connections and off-site treatment needs treatment-plant data, flagged in sm_pathway)."""
    sf = vocab.sanitation_facilities()
    ed = vocab.emptying_disposal()
    out = df.copy()
    fac = out[facility]
    improved = fac.map(sf["improved"])
    out["improved"] = improved
    out["containment"] = fac.map(sf["containment"])
    s2 = pd.to_numeric(out.get(shared), errors="coerce") if shared in out else pd.Series(np.nan, index=out.index)
    out["shared"] = np.where(s2.eq(1), True, np.where(s2.eq(2), False, np.nan))
    s4 = pd.to_numeric(out.get(emptied), errors="coerce") if emptied in out else pd.Series(np.nan, index=out.index)
    s5 = pd.to_numeric(out.get(disposal), errors="coerce") if disposal in out else pd.Series(np.nan, index=out.index)
    onsite = out["containment"].eq("onsite") & improved.eq(True)
    pathway = np.full(len(out), None, dtype=object)
    pathway[(onsite & s4.eq(2)).to_numpy()] = "in_situ"            # never emptied: contained in situ
    emptied_mask = (onsite & s4.eq(1)).to_numpy()
    pathway[emptied_mask] = s5[emptied_mask].map(ed["pathway"]).to_numpy()
    pathway[(out["containment"].eq("sewer") & improved.eq(True)).to_numpy()] = "sewer_needs_treatment_data"
    out["sm_pathway"] = pathway

    rung = np.full(len(out), None, dtype=object)
    rung[fac.eq("no_facility").to_numpy()] = "open_defecation"
    rung[(improved.eq(False) & fac.ne("no_facility")).to_numpy()] = "unimproved"
    imp = improved.eq(True).to_numpy()
    sh = pd.Series(out["shared"]).to_numpy(dtype=float)
    rung[imp & (sh == 1)] = "limited"
    rung[imp & (sh == 0)] = "basic"
    out["rung"] = rung
    return out


def classify_hygiene(df: pd.DataFrame, place: str = "H1", water: str = "H2", soap: str = "H3") -> pd.DataFrame:
    """basic / limited / no_facility; 'no permission to see' (H1 = 5) is excluded (rung None)."""
    out = df.copy()
    h1 = pd.to_numeric(out[place], errors="coerce")
    h2 = pd.to_numeric(out.get(water), errors="coerce") if water in out else pd.Series(np.nan, index=out.index)
    h3 = pd.to_numeric(out.get(soap), errors="coerce") if soap in out else pd.Series(np.nan, index=out.index)
    facility = h1.isin([1, 2, 3])
    rung = np.full(len(out), None, dtype=object)
    rung[h1.eq(4).to_numpy()] = "no_facility"
    rung[(facility & (h2.eq(2) | h3.eq(2))).to_numpy()] = "limited"
    rung[(facility & h2.eq(1) & h3.eq(1)).to_numpy()] = "basic"
    out["rung"] = rung
    return out


def survey_data_points(classified: pd.DataFrame, survey: str, year: int, weight: str = "weight",
                       members: str = "members", area: str = "area") -> pd.DataFrame:
    """Population-weighted water data points (jmp_rules schema) from a classified household survey.

    weight x members gives population weights (JMP uses population, not household, weighting).
    area column holds 'u' / 'r'; totals ('t') are computed over all households.
    Ratios (30min, premises, available, quality) are expressed among improved-source users.
    """
    d = classified.copy()
    d["_w"] = d[weight].astype(float) * (d[members].astype(float) if members in d else 1.0)
    rows = []
    groups = [("t", d)] + ([(a, g) for a, g in d.groupby(area)] if area in d else [])

    def share(g, flag, among=None):
        m = g[flag].notna() if among is None else (g[among].eq(True) & g[flag].notna())
        w = g.loc[m, "_w"]
        return 100 * np.average(g.loc[m, flag].astype(float), weights=w) if w.sum() > 0 else np.nan

    for a, g in groups:
        g = g[g["improved"].notna() | g["rung"].notna()]
        surface = g["rung"].eq("surface_water").astype(float).where(g["rung"].notna())
        vals = {"imp": share(g, "improved"), "pip": share(g.assign(piped=g["piped"].astype(float)), "piped"),
                "ns": 100 * np.average(surface.dropna(), weights=g.loc[surface.notna(), "_w"]) if surface.notna().any() else np.nan,
                "30min": share(g, "within_30min", "improved"), "premises": share(g, "on_premises", "improved"),
                "available": share(g, "available", "improved"), "quality": share(g, "free_from_contamination", "improved")}
        for var, v in vals.items():
            if not np.isnan(v):
                rows.append({"iso3": None, "source": survey, "source_type": "Survey with microdata", "year": year,
                             "service": "w", "var": var, "area": a, "value": v, "used": True})
    return pd.DataFrame(rows)
