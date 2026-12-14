"""Photo checks of mWater records by a vision-language model (`vlm_results.csv`) -> the kept record each photo shows.

A photo belongs to an mWater record; after matching it describes that record's kept representative (the record
itself, or the record of another source it was merged into). Per kept record with photos:

- photo columns (`schema.Photo`): the verdict over its photos, and the photo used (the most confident usable one);
- attributes the record leaves open are filled from that photo, read as one more statement about the object
  (`PHOTO`: its type, the sources it states, its WHO codes) and resolved by water_core's rules (`specific`, `jmp`,
  `who.columns`), so a photo of a public tap gives what a record stating a public tap gets:
  - `feature_type`: only a generic access-point type (`GENERIC`), to a specific one of the same layer;
  - `jmp_source`, `jmp_class`: only where the class is undetermined (a conflicting source is left alone);
  - `who_*`: only components that are undetermined (a hand pump: abstraction A.11, the model's hand-pump class).
  What a record states is never overwritten, and a photo contradicting the record's stated category fills nothing;
  `photo_refined` lists the columns a photo filled, and `evidence` says so.

Usable photo: not flagged (`legit`, `photo_ok`) and its class at least `config.PHOTO_MIN_CONF` likely. Duplicates
(not kept) keep their own attributes.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from water_core.columns import Marker
from water_core.drinking_water import REFINED_BY, FeatureType, Layer, Source, jmp, source, specific
from water_core.who import Code, Who, columns

log = logging.getLogger(__name__)
FT = FeatureType
# photo class (the VLM's `shows`) -> (type it gives a generic record, sources it states, WHO codes it shows). Classes
# not listed (kiosk, tank, network part, no water point, unclear, ...) state nothing.
PHOTO: dict[str, tuple[FeatureType | None, frozenset[Source], tuple[Code, ...]]] = {
    "tap / standpipe (public)": (FT.water_tap, frozenset({Source.public_tap}), ()),
    "tap (household or yard)": (None, frozenset({Source.piped}), ()),
    # a hand pump sits on a borehole or a protected dug well: improved either way (jmp_source: conflicting)
    "handpump": (FT.water_well, frozenset({Source.borehole, Source.protected_well}), (Who.A_11,)),
    "motorized pump / borehole": (FT.water_well, frozenset({Source.borehole}), ()),
    "protected dug well": (FT.water_well, frozenset({Source.protected_well}), ()),
    "open / unprotected well": (FT.water_well, frozenset({Source.unprotected_well}), ()),
    "spring / spring box": (FT.spring, frozenset({Source.spring}), ()),
    "rainwater harvesting": (None, frozenset({Source.rainwater}), ()),
    "surface water": (None, frozenset({Source.surface_water}), ()),
}  # fmt: skip
GENERIC = {FT.water_point, FT.drinking_water_point, FT.other_with_drinking_water}  # types a photo may make specific
WHO_COLS = ["who_source", "who_intake", "who_abstraction", "who_treatment", "who_distribution", "who_household"]
PHOTO_COLS = ["photo_check", "photo_id", "photo_shows", "photo_conf", "photo_refined"]


def read(path: Path) -> pd.DataFrame:
    """The checks: mWater feature_id, class, its probability, verdict (one row per record)."""
    cols = ["mwater_feature_id", "shows", "shows_conf", "photo_ok", "legit"]
    df = pd.read_csv(path, usecols=cols, dtype={"photo_ok": "boolean", "legit": "boolean"})
    df = df.rename(columns={"mwater_feature_id": "photo_id"}).drop_duplicates("photo_id", keep="last")
    df["ok"] = df.legit.fillna(False) & df.photo_ok.fillna(False)
    return df.reset_index(drop=True)


def read_empty() -> pd.DataFrame:
    return pd.DataFrame({"photo_id": [], "shows": [], "shows_conf": [], "photo_ok": [], "legit": [], "ok": []})


def compatible(stated: Source, photo: frozenset[Source]) -> bool:
    """A source a record states agrees with a photo's: one of them, or one refining or refined by one of them."""
    return any(stated == p or stated in REFINED_BY.get(p, ()) or p in REFINED_BY.get(stated, ()) for p in photo)


def refine(r, shows: str) -> dict[str, str]:
    """The attributes a photo of class `shows` fills on record `r` (a row of the merged table)."""
    ft_photo, stated, codes = PHOTO[shows]
    if r.layer != Layer.access_point:
        return {}
    out: dict[str, str] = {}
    ft = FT(r.feature_type)
    if r.jmp_source not in set(Marker) and not compatible(Source(r.jmp_source), stated):
        return {}  # the photo contradicts the record's own category (piped, but a dug well in the photo): no statement
    if ft in GENERIC and ft_photo is not None and ft_photo.layer == ft.layer:
        ft = out["feature_type"] = ft_photo
    if r.jmp_class == Marker.undetermined and r.jmp_source != Marker.conflicting:
        js, jc = jmp(specific(ft, stated), ft.layer)
        if jc != Marker.undetermined:
            out["jmp_source"], out["jmp_class"] = str(js), str(jc)
    src = source(ft, stated)
    photo_who = columns([*codes, *ft.who, *(src.who if isinstance(src, Source) else ())])
    for col in WHO_COLS:
        name = col.removeprefix("who_")
        if getattr(r, col) == Marker.undetermined and photo_who[name] != Marker.undetermined:
            out[col] = photo_who[name]
    return out


def apply(merged: pd.DataFrame, checks: pd.DataFrame, min_conf: float) -> pd.DataFrame:
    """The merged table with the photo columns, and the kept records' open attributes filled from their photos."""
    out = merged.copy()
    for c in PHOTO_COLS:
        out[c] = np.nan if c == "photo_conf" else None
    idx = pd.Series(out.index, index=out.feature_id)
    checks = checks[checks.photo_id.isin(idx.index)].copy()
    row = idx[checks.photo_id].to_numpy()
    dup = out.duplicate_of.to_numpy()[row]
    checks["target"] = np.where(out.kept.to_numpy()[row], out.feature_id.to_numpy()[row], dup)
    checks = checks[checks.target.isin(idx[out.kept.to_numpy()].index)]
    checks["usable"] = checks.ok & (checks.shows_conf >= min_conf) & checks.shows.isin(PHOTO.keys())
    # per kept record: the photo shown (usable first, then the most confident) and the verdict over all its photos
    best = checks.sort_values(["usable", "shows_conf"], ascending=False).drop_duplicates("target")
    verdict = checks.groupby("target").ok.any().map({True: "verified", False: "flagged"})
    at = idx[best.target].to_numpy()
    out.loc[at, "photo_check"] = verdict[best.target].to_numpy()
    out.loc[at, "photo_id"] = best.photo_id.to_numpy()
    out.loc[at, "photo_shows"] = best.shows.to_numpy()
    out.loc[at, "photo_conf"] = best.shows_conf.round(4).to_numpy()
    # the fills, computed on the photographed records only and written once per column (a write per cell of the
    # full table copies its column under copy-on-write)
    use = best.usable.to_numpy()
    rows = out.loc[at[use], ["layer", "feature_type", "jmp_source", "jmp_class", "evidence", *WHO_COLS]]
    changes: dict[str, dict[int, str]] = {}
    for (i, r), b in zip(rows.iterrows(), best[use].itertuples(index=False), strict=True):
        if not (new := refine(r, b.shows)):
            continue
        if "feature_type" in new:
            new["layer"] = FT(new["feature_type"]).layer.value
        note = f"photo: {b.shows} ({100 * b.shows_conf:.0f} %, {b.photo_id})"
        new["evidence"] = f"{r.evidence}; {note}" if pd.notna(r.evidence) else note
        new["photo_refined"] = ";".join(k for k in new if k not in ("layer", "evidence"))
        for col, value in new.items():
            changes.setdefault(col, {})[i] = value
    for col, values in changes.items():
        out.loc[list(values), col] = list(values.values())
    filled = {c: len(v) for c, v in changes.items() if c not in ("layer", "evidence", "photo_refined")}
    log.info("photos: %d checks on %d kept records (%d verified, %d flagged), %d usable; filled %s",
             len(checks), len(best), (verdict == "verified").sum(), (verdict == "flagged").sum(), best.usable.sum(),
             filled)  # fmt: skip
    return out
