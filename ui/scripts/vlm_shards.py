"""VLM photo checks (scripts/vlm_check_photos.py output CSV) -> ui/public/vlm/<xx>.json for the point popup.

One file per first two characters of the mWater _id (256 files, ~375 rows each), so a click fetches only its own
shard. Each file maps _id -> the fields the popup shows; the map points carry feature_id = "mwater:<_id>".

    python ui/scripts/vlm_shards.py <vlm csv> [out dir, default ui/public/vlm]
"""

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

csv.field_size_limit(sys.maxsize)


def num(x: str) -> float | None:
    try:
        return round(float(x), 3)
    except ValueError:
        return None


def flag(x: str) -> bool | None:
    return {"true": True, "false": False}.get(x.strip().lower())


def row(r: dict[str, str]) -> dict:
    img = re.search(r"/images/([0-9a-fA-F]+)", r.get("photo_url", ""))
    out = {
        "img": img.group(1) if img else r.get("photo_url") or None,  # mWater image id (or the URL as given)
        "shows": r.get("shows") or None,
        "shows_conf": num(r.get("shows_conf", "")),
        "shows_2nd": r.get("shows_2nd") or None,
        "shows_2nd_conf": num(r.get("shows_2nd_conf", "")),
        "photo_ok": flag(r.get("photo_ok", "")),
        "legit": flag(r.get("legit", "")),
        "subtype": r.get("subtype") or None,
        "subtype_ok": r.get("subtype_ok") or None,
        "confidence": r.get("confidence") or None,
        "reason": r.get("reason") or None,
        "model": r.get("model") or None,
        "checked": (r.get("checked_at") or "")[:10] or None,
    }
    return {k: v for k, v in out.items() if v is not None}


def main(src: Path, dest: Path) -> None:
    shards: dict[str, dict[str, dict]] = defaultdict(dict)
    with src.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            _id = r["_id"].strip()
            if _id:
                shards[_id[:2].lower()][_id] = row(r)  # a later row of the same _id wins
    dest.mkdir(parents=True, exist_ok=True)
    for old in dest.glob("*.json"):
        old.unlink()
    for key, rows in shards.items():
        (dest / f"{key}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n = sum(map(len, shards.values()))
    size = sum(p.stat().st_size for p in dest.glob("*.json")) / 1e6
    print(f"{n} checked points -> {len(shards)} shards in {dest} ({size:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    here = Path(__file__).resolve().parent.parent
    main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) == 3 else here / "public" / "vlm")
