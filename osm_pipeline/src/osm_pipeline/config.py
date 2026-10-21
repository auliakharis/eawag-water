"""Where an OSM step runs. Shared paths come from water_core ($WATER_DATA); OSM-specific settings from:

- OSM_PBF: extract to read instead of the area's default (required for `world`)
- OSM_BACKEND: geometry backend, pyosmium (default) or quackosm
- TMPDIR: scratch space for quackosm (the job-local disk under SLURM)
"""

import os
from dataclasses import dataclass
from pathlib import Path

from water_core.config import Area, Data, area

SOURCE = "osm"
EXTRACTS = {  # default extract per area, under $WATER_DATA
    "dach": "dach-261004.osm.pbf",
    "africa": "africa-261015.osm.pbf",
    "south_america": "south-america-261019.osm.pbf",
}
LAND = "land-polygons/simplified-land-polygons-complete-3857/simplified_land_polygons.shp"  # osmdata.openstreetmap.de
BACKENDS = ("pyosmium", "quackosm")


@dataclass(frozen=True)
class Context:
    area: Area
    pbf: Path
    data: Data
    backend: str = "pyosmium"

    @classmethod
    def from_env(cls, name: str, pbf: Path | None = None, backend: str | None = None) -> "Context":
        backend = backend or os.environ.get("OSM_BACKEND") or "pyosmium"
        if backend not in BACKENDS:
            raise SystemExit(f"unknown backend {backend!r}; choose from {BACKENDS}")
        data = Data.from_env()
        source = pbf or os.environ.get("OSM_PBF") or (name in EXTRACTS and data.root / EXTRACTS[name])
        if not source:
            raise SystemExit(f"area {name!r} has no default extract: set OSM_PBF or pass --pbf")
        return cls(area(name), Path(source).resolve(), data, backend)

    @property
    def cache(self) -> Path:
        """Filtered extracts, GeoParquet conversions and tag counts; safe to delete."""
        return self.data.derived(SOURCE) / "cache"

    @property
    def tmp(self) -> Path:
        return Path(os.environ.get("TMPDIR") or self.cache / "tmp")

    @property
    def land(self) -> Path:
        return self.data.root / LAND

    def features(self, category: str) -> Path:
        return self.data.features(SOURCE, self.area.name, category)

    def outputs(self, category: str) -> Path:
        return self.data.outputs(SOURCE, self.area.name, category)
