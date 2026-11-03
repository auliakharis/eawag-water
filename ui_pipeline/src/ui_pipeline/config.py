"""UI settings and inputs. Paths come from water_core ($WATER_DATA):

```
derived/merged/features/<area or world>/drinking_water.parquet   kept records (merge_pipeline)
derived/regions/<area or world>.parquet                          admin regions
population/hrsl/hrsl_general-latest.vrt                          HRSL population, 1 arcsec (Meta / CIESIN)
population/worldbank_population.csv                              country names (optional)
──▶ derived/ui/<area>/        the map's files
    derived/ui/cache/<area>/  population cells, density grids (safe to delete)
```
"""

import os
from pathlib import Path

from water_core.config import Area, Data
from water_core.drinking_water import NAME

SOURCE = "ui"
AP_CLASSES = ("tap", "hand_pump", "open_well", "other")  # access-point classes (access.capacity_class)
INFRA = ("water_tower", "storage_tank", "reservoir_covered", "water_works", "reservoir", "spring_box")
TYPES = (*AP_CLASSES, *INFRA)  # model type codes (chunk files), also the tie-break order
AS_CLASS = {"spring_box": "other"}  # spring boxes are modelled as access points of class other
# per class: radius (m), capacity (people), enabled. Access points: Sphere capacities, 500 m. Infrastructure:
# placeholders (assumptions, not Sphere); open reservoirs (mostly dams, ponds) off by default.
ASSUMPTIONS = {
    "tap": (500, 250, True), "hand_pump": (500, 500, True), "open_well": (500, 400, True), "other": (500, 250, True),
    "water_tower": (2000, 2000, True), "storage_tank": (1000, 500, True), "reservoir_covered": (2000, 5000, True),
    "water_works": (5000, 50000, True), "reservoir": (2000, 5000, False),
}  # fmt: skip
SCENARIOS = ("all", "excl_nf")  # every kept point; without availability == non_functional
BANDS = (100, 250, 500, 1000, 2000, 5000, 10000)  # m, distance bands to the nearest access point / facility
POP_RES = 9  # H3 cells of the population (model units and chunk files)
CHUNK_RES = 3  # H3 parents of the chunk files (chunks/<id>.bin.gz)
HEX = {4: (0, 5), 5: (6, 7), 6: (8, 8)}  # H3 resolution: min, max zoom of hex.pmtiles (the finest: stats table)
RECENT_YEARS = 5  # observed within: recent
WINDOW = 3600  # HRSL pixels per work unit (1 degree): ~0.6 GB peak per worker in dense windows
WORKERS = int(os.environ.get("UI_WORKERS", 4))  # processes of the HRSL pass and population tiles, KD-tree threads
GDAL_CACHE_MB = 256  # GDAL block cache per process (GDAL's default, 5% of RAM, is per worker)
GRID = {"3s": 3, "30s": 30}  # density grids of the population layer, in HRSL pixels
POP_ZOOMS = {"30s": (3, 8), "3s": (9, 11)}  # population.pmtiles zooms drawn from each grid
AVAILABILITY = ("functional", "seasonal", "non_functional", "undetermined", "conflicting")
JMP = ("improved", "unimproved", "surface_water", "undetermined", "conflicting")


def first(data: Data, area: Area, path) -> Path:
    """The area's file, else the world's."""
    paths = [path(a) for a in (area.name, "world")]
    return next((p for p in paths if p.is_file()), paths[0])


def inputs(data: Data, area: Area) -> dict[str, Path]:
    pop = data.root / "population"
    return {
        "water": first(data, area, lambda a: data.features("merged", a, NAME)),
        "regions": first(data, area, data.regions),
        "hrsl": pop / "hrsl" / "hrsl_general-latest.vrt",
        "names": pop / "worldbank_population.csv",
    }


def out(data: Data, area: Area) -> Path:
    return data.derived(SOURCE) / area.name


def cache(data: Data, area: Area) -> Path:
    return data.derived(SOURCE) / "cache" / area.name
