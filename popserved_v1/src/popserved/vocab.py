"""Harmonised vocabularies: loading, validation and label matching.

The YAML files under popserved/reference are the single source of truth for definitions. This module
exposes them as DataFrames/dicts and provides `match_label`, which maps free-text survey response labels
(e.g. "Tube well or borehole", "piped to neighbor") to harmonised ids.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import pandas as pd
import yaml

from .paths import REFERENCE

LADDER_ORDER = {
    "water": ["safely_managed", "basic", "limited", "unimproved", "surface_water"],
    "sanitation": ["safely_managed", "basic", "limited", "unimproved", "open_defecation"],
    "hygiene": ["basic", "limited", "no_facility"],
}


@lru_cache(maxsize=None)
def _load(name: str) -> dict:
    with open(REFERENCE / name, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def water_sources() -> pd.DataFrame:
    return pd.DataFrame(_load("water_sources.yaml")["sources"]).set_index("id")


def sanitation_facilities() -> pd.DataFrame:
    return pd.DataFrame(_load("sanitation_facilities.yaml")["facilities"]).set_index("id")


def emptying_disposal() -> pd.DataFrame:
    return pd.DataFrame(_load("sanitation_facilities.yaml")["emptying_disposal"]).set_index("cq_code")


def service_ladders() -> dict:
    return _load("service_ladders.yaml")


def who_systems() -> dict:
    return _load("who_systems.yaml")


def who_technologies() -> pd.DataFrame:
    return pd.DataFrame(_load("who_technologies.yaml")["technologies"]).set_index("code")


def capacity_defaults() -> dict:
    return _load("capacity_defaults.yaml")


def cq_codes(kind: str = "water") -> dict[int, str]:
    """JMP 2018 core-question response code -> harmonised id (W1/W2 for water, S1 for sanitation)."""
    df = water_sources() if kind == "water" else sanitation_facilities()
    return {int(c): i for i, c in df["cq_code"].items() if pd.notna(c)}


# --------------------------------------------------------------------------- label matching

# Frequent non-English questionnaire terms (pt/es/fr) and spelling variants, applied after accent removal.
_TRANSLATE = [
    (r"\b(nao|no|non) (protegid[oa]s?|protege[e]?s?)\b", "unprotected"), (r"\bprotegid[oa]s?\b|\bprotege[e]?s?\b", "protected"),
    (r"\bpo[cz]os?\b|\bpuits\b", "well"), (r"\b(agua|eau) (da|de) (chuva|lluvia|pluie)\b", "rainwater"),
    (r"\b(rio|riviere|fleuve)\b", "river"), (r"\b(nascente|fuente|manantial)\b", "spring"),
    (r"\b(latrina|letrina)s?\b", "latrine"), (r"\b(nao|no|non) melhorad[oa]\b|\bno mejorad[oa]\b", "unimproved"),
    (r"\bfos(s)?a septica\b|\bfosse septique\b", "septic tank"), (r"\bdugwell\b", "dug well"),
    (r"\bfacilities\b", "facility"), (r"\bnot in universe\b|\bniu\b|^n/?r$|\bnon (pas )?disponible\b", "missing"),
    (r"\bk ?vip\b", "vip"), (r"\bflushed\b", "flush"),
]


def normalise_label(text: str) -> str:
    """Lower-case, strip accents/punctuation, unify spelling variants, translate common pt/es/fr terms."""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    t = t.lower().replace("neighbor", "neighbour").replace("&", " and ")
    t = re.sub(r"[^a-z0-9/ ]+", " ", t)
    t = re.sub(r"\s*/\s*", "/", t)
    t = re.sub(r"\b(spring|well|river|pond|lake|stream|tap|canal|dam|pipe|latrine|toilet)s\b", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    for pattern, repl in _TRANSLATE:
        t = re.sub(pattern, repl, t)
    return t


@lru_cache(maxsize=None)
def _synonym_index(kind: str) -> dict[str, str]:
    df = water_sources() if kind == "water" else sanitation_facilities()
    index: dict[str, str] = {}
    for sid, row in df.iterrows():
        for s in [row["label"], *(row.get("synonyms") or [])]:
            index.setdefault(normalise_label(s), sid)
    return index


@lru_cache(maxsize=None)
def _rules(kind: str) -> list[tuple[re.Pattern, str]]:
    data = _load("water_sources.yaml" if kind == "water" else "sanitation_facilities.yaml")
    return [(re.compile(r["pattern"]), r["id"]) for r in data.get("match_rules", [])]


@lru_cache(maxsize=None)
def _crosswalk_index(kind: str) -> dict[str, str]:
    """Labels learned from JMP country files (reference/jmp_label_crosswalk_<kind>.csv), if generated."""
    path = REFERENCE / f"jmp_label_crosswalk_{kind}.csv"
    if not path.exists():
        return {}
    cw = pd.read_csv(path)
    cw = cw[cw["harmonised_id"].notna() & (cw["share_of_label"] >= 0.8)]
    return dict(zip(cw["label_norm"], cw["harmonised_id"]))


def match_label(text: str, kind: str = "water", *, use_crosswalk: bool = True) -> tuple[str | None, str]:
    """Map a survey response label to a harmonised id.

    Returns (id, how) where how is 'synonym', 'crosswalk', 'rule', 'contains' or 'unmatched'. Matching
    order: exact synonym -> exact JMP-crosswalk label -> ordered keyword rules -> longest contained synonym.
    """
    norm = normalise_label(text)
    if not norm:
        return None, "unmatched"
    syn = _synonym_index(kind)
    if norm in syn:
        return syn[norm], "synonym"
    cw = _crosswalk_index(kind) if use_crosswalk else {}
    if norm in cw:
        return cw[norm], "crosswalk"
    for pattern, sid in _rules(kind):
        if pattern.search(norm):
            return sid, "rule"
    # Longest contained synonym wins ("unprotected well" must beat "well"); require >= 2 words or >= 6 chars
    hits = [(len(s), sid) for s, sid in syn.items() if (len(s) >= 6 or " " in s) and re.search(rf"\b{re.escape(s)}\b", norm)]
    if hits:
        return max(hits)[1], "contains"
    return None, "unmatched"


def validate() -> list[str]:
    """Consistency checks over the reference files; returns a list of problems (empty if consistent)."""
    problems: list[str] = []
    ws = water_sources()
    if ws.index.duplicated().any():
        problems.append("duplicate water source ids")
    codes = ws["cq_code"].dropna()
    if codes.duplicated().any():
        problems.append("duplicate W1 codes")
    for sid, row in ws.iterrows():
        if row["improved"] is False and row["piped"] is True:
            problems.append(f"{sid}: unimproved but piped")
        if row["location"] not in ("on_premises", "off_premises", "ask", "secondary"):
            problems.append(f"{sid}: bad location {row['location']}")
    rungs = {r["id"] for r in service_ladders()["water"]["rungs"]}
    for sid, row in ws.iterrows():
        floor = row["ladder_floor"]
        if not pd.isna(floor) and floor not in rungs | {"improved"}:
            problems.append(f"{sid}: unknown ladder_floor {floor}")
    techs = who_technologies()
    systems = {s["number"] for s in who_systems()["system_templates"]}
    for code, row in techs.iterrows():
        bad = set(row["applicable_systems"]) - systems
        if bad:
            problems.append(f"{code}: unknown system numbers {bad}")
    for kind in ("water", "sanitation"):
        ids = set((water_sources() if kind == "water" else sanitation_facilities()).index)
        problems += [f"{kind} rule -> unknown id {sid}" for _, sid in _rules(kind) if sid not in ids]
    for name, cls in capacity_defaults()["technology_capacity_class"].items():
        if cls not in capacity_defaults()["capacity_per_point"]:
            problems.append(f"capacity class {cls} for '{name}' undefined")
    return problems
