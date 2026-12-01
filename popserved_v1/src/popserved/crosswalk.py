"""Survey-label crosswalks learned from the JMP's own classification of national surveys.

Every JMP country file records, for each survey/census, the original response labels and the JMP
category each label was assigned to. Pooling those across countries gives a large, evidence-based
crosswalk from free-text labels to harmonised ids -- the core of harmonising new national datasets.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import vocab
from .ingest import jmp

WATER_MAP = {
    ("Tap water", "Piped water into dwelling"): "piped_into_dwelling",
    ("Tap water", "Piped water to yard/plot"): "piped_to_yard_plot",
    ("Tap water", "Public tap, standpipe"): "public_tap_standpipe",
    ("Tap water", "Other"): "piped_other",  # refined to piped_to_neighbour from the label, below
    ("Ground water", "Tubewell, borehole"): "borehole_tubewell",
    ("Ground water", "Protected well"): "protected_dug_well",
    ("Ground water", "Unprotected well"): "unprotected_dug_well",
    ("Ground water", "Protected spring"): "protected_spring",
    ("Ground water", "Unprotected spring"): "unprotected_spring",
    ("Rainwater", "Covered cistern/tank"): "rainwater_collection",
    ("Rainwater", "Uncovered cistern/tank"): "rainwater_collection",
    ("Rainwater", None): "rainwater_collection",
    ("Packaged water", "Bottled water"): "bottled_water",
    ("Packaged water", "Sachet water"): "sachet_water",
    ("Other improved sources", "Cart with small tank/drum"): "cart_small_tank",
    ("Other improved sources", "Tanker truck provided"): "tanker_truck",
    ("Other improved sources", "Other"): "other_improved",
    ("Other non-improved", "Other"): "other_unimproved",
    ("DK/missing", None): "dk_missing",
}
WATER_LEVEL1 = {"Surface water": "surface_water", "DK/missing": "dk_missing"}
# Aggregate categories (e.g. 'All wells', 'Piped on premises') deliberately map to None.

SANITATION_FLUSH = {
    "to piped sewer system": "flush_to_sewer",
    "to septic tank": "flush_to_septic_tank",
    "to pit": "flush_to_pit",
    "to unknown place/ not sure/DK": "flush_unknown_destination",
    "to elsewhere": "flush_to_open_drain",
}
SANITATION_MAP = {
    ("Dry latrines", "Ventilated Improved Pit latrine"): "vip_latrine",
    ("Dry latrines", "Pit latrine with slab/covered latrine"): "pit_latrine_with_slab",
    ("Dry latrines", "Pit latrine without slab/open pit"): "pit_latrine_without_slab",
    ("Dry latrines", "Bucket latrine"): "bucket",
    ("Dry latrines", "Hanging toilet/hanging latrine"): "hanging_latrine",
}
SANITATION_LEVEL1 = {"Composting toilets": "composting_toilet", "No facility, bush, field": "no_facility",
                     "Other improved": "other_improved", "Other unimproved": "other_unimproved",
                     "DK/missing": "dk_missing"}


def harmonise_category(kind: str, level1: str | None, level2: str | None, label: str = "") -> str | None:
    if kind == "water":
        if level1 in WATER_LEVEL1:
            return WATER_LEVEL1[level1]
        hid = WATER_MAP.get((level1, level2))
        if hid == "piped_other" and "neighbour" in vocab.normalise_label(label):
            return "piped_to_neighbour"
        if hid == "piped_other" and "kiosk" in vocab.normalise_label(label):
            return "water_kiosk"
        return hid
    if level1 in SANITATION_LEVEL1:
        return SANITATION_LEVEL1[level1]
    if level1 and ("flush" in level1.lower()):
        return SANITATION_FLUSH.get(level2)
    return SANITATION_MAP.get((level1, level2))


def build_label_crosswalk(country_files: list[Path], kind: str = "water") -> pd.DataFrame:
    """Pool survey label classifications across JMP country files into one crosswalk table."""
    sheet = "Water Data" if kind == "water" else "Sanitation Data"
    rows = pd.concat([jmp.read_label_crosswalk(f, sheet=sheet) for f in country_files], ignore_index=True)
    rows["label_norm"] = rows["label"].map(vocab.normalise_label)
    rows["harmonised_id"] = [harmonise_category(kind, a, b, c)
                             for a, b, c in zip(rows["jmp_level1"], rows["jmp_level2"], rows["label"])]
    g = (rows.groupby(["label_norm", "jmp_level1", "jmp_level2", "harmonised_id"], dropna=False)
             .agg(n_surveys=("survey", "nunique"), n_countries=("iso3", "nunique"),
                  countries=("iso3", lambda s: ";".join(sorted(set(s)))), label_example=("label", "first"))
             .reset_index())
    g["share_of_label"] = g["n_surveys"] / g.groupby("label_norm")["n_surveys"].transform("sum")
    g.insert(0, "kind", kind)
    return g.sort_values(["label_norm", "n_surveys"], ascending=[True, False]).reset_index(drop=True)


def matcher_agreement(crosswalk: pd.DataFrame, kind: str = "water") -> pd.DataFrame:
    """How often vocab.match_label (synonyms only) reproduces the JMP classification of each label."""
    cw = crosswalk[crosswalk["harmonised_id"].notna()].copy()
    res = [vocab.match_label(lbl, kind, use_crosswalk=False) for lbl in cw["label_norm"]]
    cw["matched_id"] = [r[0] for r in res]
    cw["match_how"] = [r[1] for r in res]
    cw["agree"] = cw["matched_id"] == cw["harmonised_id"]
    return cw
