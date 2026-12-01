"""Administrative boundaries from geoBoundaries (gbOpen release; licence varies by country)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import requests

from .. import paths
from ..sources import fetch

API = "https://www.geoboundaries.org/api/current/gbOpen/{iso3}/{level}/"
META_KEYS = ("boundaryID", "boundaryName", "boundaryType", "boundaryCanonical", "admUnitCount",
             "boundaryYearRepresented", "boundarySource", "boundaryLicense", "gjDownloadURL")


@lru_cache(maxsize=None)
def catalogue(level: str = "ADM1") -> dict[str, dict]:
    """Metadata of every gbOpen boundary set at `level`, keyed by ISO3 (one API call, cached on disk)."""
    dest = paths.RAW / "boundaries" / f"gbOpen-ALL-{level}.json"
    fetch(API.format(iso3="ALL", level=level), dest)
    return {m["boundaryISO"]: m for m in json.loads(dest.read_text())}


def geoboundaries(iso3: str, level: str = "ADM1", simplified: bool = False) -> tuple[Path, dict]:
    """Download (if needed) and return (geojson path, metadata incl. licence and source).

    simplified=True uses geoBoundaries' simplified geometry (same units, far fewer vertices), which is
    what the global run uses: it keeps rasterisation fast and the published geometry small.
    """
    iso3 = iso3.upper()
    meta = catalogue(level).get(iso3) or requests.get(API.format(iso3=iso3, level=level), timeout=120).json()
    suffix = "_simplified" if simplified else ""
    dest = paths.RAW / "boundaries" / f"geoBoundaries-{iso3}-{level}{suffix}.geojson"
    fetch(meta["simplifiedGeometryGeoJSON" if simplified else "gjDownloadURL"], dest)
    return dest, {k: meta.get(k) for k in META_KEYS}
