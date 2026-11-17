"""Merge settings and inputs. Paths come from water_core ($WATER_DATA): every
`derived/<source>/features/<area>/drinking_water.parquet`, else the source's world dataset read for the area; the
photo checks `PHOTOS` (optional)."""

from pathlib import Path

from water_core.config import Area, Data
from water_core.drinking_water import NAME

SOURCE = "merged"  # derived/merged/, outputs/merged/
SOURCES = ["osm", "wpdx", "mwater"]  # rank order: earlier sources represent clusters; unlisted rank last
NEAR_M = 10  # to the nearest representative within: cross-source duplicate
CANDIDATE_M = 50  # pairs of records still kept up to this: listed for review, not flagged
PHOTOS = "vlm_results.csv"  # photo checks of mWater records under $WATER_DATA (photos.py); optional
PHOTO_MIN_CONF = 0.8  # a photo's class fills open attributes from this probability on


def inputs(data: Data, area: Area) -> dict[str, Path]:
    """Source -> its dataset of the area, else its world dataset."""
    found = {}
    for folder in sorted(data.root.glob("derived/*/features")):
        source = folder.parent.name
        paths = [data.features(source, a, NAME) for a in dict.fromkeys([area.name, "world"])]
        if source != SOURCE and (path := next((p for p in paths if p.is_file()), None)):
            found[source] = path
    return found


def photos(data: Data) -> Path:
    return data.root / PHOTOS
