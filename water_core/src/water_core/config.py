"""Study areas and the data layout shared by all pipelines, under $WATER_DATA (default: <repo>/data).

```
derived/regions/<area>.parquet                     admin regions (built by osm_pipeline, used by every source)
derived/<source>/features/<area>/<category>.parquet  one dataset per source
derived/<source>/...                               the source's own caches
outputs/<source>/<area>/<category>/                files for review
```
"""

import os
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# 54 states + EH and SH; Réunion and Mayotte are part of FR (admin_level=2)
AFRICA = frozenset({
    "AO", "BF", "BI", "BJ", "BW", "CD", "CF", "CG", "CI", "CM", "CV", "DJ", "DZ", "EG", "EH", "ER", "ET", "GA", "GH",
    "GM", "GN", "GQ", "GW", "KE", "KM", "LR", "LS", "LY", "MA", "MG", "ML", "MR", "MU", "MW", "MZ", "NA", "NE", "NG",
    "RW", "SC", "SD", "SH", "SL", "SN", "SO", "SS", "ST", "SZ", "TD", "TG", "TN", "TZ", "UG", "ZA", "ZM", "ZW",
})  # fmt: skip
# 12 states + FK; French Guiana is part of FR, Panama/Trinidad and Tobago are clipped neighbours, South Georgia is
# uninhabited
SOUTH_AMERICA = frozenset({"AR", "BO", "BR", "CL", "CO", "EC", "FK", "GY", "PE", "PY", "SR", "UY", "VE"})


@dataclass(frozen=True)
class Area:
    name: str
    countries: frozenset[str] | None  # ISO 3166-1 alpha-2; None: all
    equal_area_crs: str

    def includes(self, country: str) -> bool:
        return self.countries is None or country in self.countries


AREAS = {
    "dach": Area("dach", frozenset({"DE", "AT", "CH", "LI"}), "EPSG:3035"),  # ETRS89-LAEA
    "africa": Area("africa", AFRICA, "ESRI:102022"),  # Africa Albers
    "south_america": Area("south_america", SOUTH_AMERICA, "ESRI:102033"),  # South America Albers
    "world": Area("world", None, "EPSG:8857"),  # Equal Earth
}


def area(name: str) -> Area:
    if name not in AREAS:
        raise SystemExit(f"unknown area {name!r}; choose from {sorted(AREAS)}")
    return AREAS[name]


@dataclass(frozen=True)
class Data:
    root: Path

    @classmethod
    def from_env(cls) -> "Data":
        return cls(Path(os.environ.get("WATER_DATA") or REPO / "data").resolve())

    def regions(self, area: str) -> Path:
        return self.root / "derived" / "regions" / f"{area}.parquet"

    def derived(self, source: str) -> Path:
        return self.root / "derived" / source

    def features(self, source: str, area: str, category: str) -> Path:
        return self.derived(source) / "features" / area / f"{category}.parquet"

    def outputs(self, source: str, area: str, category: str) -> Path:
        return self.root / "outputs" / source / area / category
