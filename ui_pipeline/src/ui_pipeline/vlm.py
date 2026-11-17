"""Photo checks of mWater records by a vision-language model (vlm_results.csv) -> vlm/ next to the map's files:

vlm/meta.json   shard count, model, rows written, date range
vlm/<n>.json    {kept feature_id: [check, ...]} for the kept records whose id hashes to shard n (fnv1a32 % SHARDS)

A check is attached to the kept record it is shown as on the map: the mWater record itself if kept, else the record
it was merged into (duplicate_of), so a WPdx or OSM point merged with an mWater point shows that point's photo. The
photos stay on mWater's server (photo_url); only the URLs and verdicts are written.
"""

import json
import logging
import shutil
from pathlib import Path

import pandas as pd

from water_core.config import Area

log = logging.getLogger(__name__)
SHARDS = 1024  # ~60 k checks in Africa: ~25 kB per shard
FIELDS = ["mwater_feature_id", "name", "subtype", "photo_url", "reason", "shows", "shows_conf", "shows_2nd",
          "shows_2nd_conf", "photo_ok", "subtype_ok", "confidence", "legit", "model", "checked_at"]  # fmt: skip


def fnv1a(s: str) -> int:
    """32-bit FNV-1a of the UTF-8 bytes (mirrored in ui/src/vlm.ts)."""
    h = 0x811C9DC5
    for b in s.encode():
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def shard(feature_id: str) -> int:
    return fnv1a(feature_id) % SHARDS


def read(csv: Path) -> pd.DataFrame:
    df = pd.read_csv(csv, usecols=FIELDS, dtype={"photo_ok": "boolean", "legit": "boolean"})
    df = df.drop_duplicates("mwater_feature_id", keep="last").reset_index(drop=True)
    return df.astype(object).where(df.notna(), None)  # Python values, missing as None


def attach(checks: pd.DataFrame, water: Path, area: Area) -> pd.Series:
    """Kept feature_id each check is shown as (NaN: not in the area's merged records)."""
    filters = [("country", "in", sorted(area.countries))] if area.countries else None
    rec = pd.read_parquet(water, columns=["feature_id", "kept", "duplicate_of"], filters=filters)
    kept = rec.feature_id[rec.kept.fillna(False).astype(bool)]
    rec = rec.set_index("feature_id").reindex(checks.mwater_feature_id)
    target = rec.index.to_series().where(rec.kept.fillna(False).astype(bool), rec.duplicate_of)
    return pd.Series(target.where(target.isin(kept)).to_numpy(), index=checks.index)


def entry(r) -> dict:
    """One check, compact: empty fields omitted, confidences in percent."""
    pct = lambda v: None if v is None else round(100 * v, 1)  # noqa: E731
    e = {"id": r.mwater_feature_id, "name": r.name, "subtype": r.subtype, "photo": r.photo_url, "shows": r.shows,
         "shows_pct": pct(r.shows_conf), "shows_2nd": r.shows_2nd, "shows_2nd_pct": pct(r.shows_2nd_conf),
         "photo_ok": r.photo_ok, "subtype_ok": r.subtype_ok, "confidence": r.confidence, "legit": r.legit,
         "reason": r.reason, "checked": r.checked_at and r.checked_at[:10]}  # fmt: skip
    return {k: v for k, v in e.items() if v is not None and v != ""}


def write(csv: Path, water: Path, area: Area, dest: Path) -> int:
    """Write dest/vlm/ (replacing it); returns the number of checks written."""
    checks = read(csv)
    checks["target"] = attach(checks, water, area)
    found = checks.dropna(subset=["target"])
    found = found.assign(own=found.target != found.mwater_feature_id).sort_values(["target", "own"])
    shards: dict[int, dict[str, list]] = {}
    for target, r in zip(found.target, found.itertuples(index=False), strict=True):
        shards.setdefault(shard(target), {}).setdefault(target, []).append(entry(r))
    tmp, out = dest / "vlm.tmp", dest / "vlm"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for n, doc in shards.items():
        (tmp / f"{n}.json").write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False))
    meta = {"shards": SHARDS, "hash": "fnv1a32", "source": csv.name, "rows": len(checks), "written": len(found),
            "kept_points": int(found.target.nunique()), "merged": int(found.own.sum()),
            "models": sorted(checks.model.dropna().unique().tolist()),
            "checked": [checks.checked_at.dropna().min()[:10], checks.checked_at.dropna().max()[:10]]}  # fmt: skip
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1))
    old = dest / "vlm.old"  # swap by two renames: the map never sees vlm/ missing for longer than that
    shutil.rmtree(old, ignore_errors=True)
    if out.exists():
        out.rename(old)
    tmp.rename(out)
    shutil.rmtree(old, ignore_errors=True)
    log.info("vlm: %d of %d checks on %d map points (%d via a merged duplicate), %d shards",
             len(found), len(checks), meta["kept_points"], meta["merged"], len(shards))  # fmt: skip
    return len(found)
