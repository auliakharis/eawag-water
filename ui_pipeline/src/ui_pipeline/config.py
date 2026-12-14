"""UI settings: model assumptions, scenarios, resolutions, zooms. Where the files are: ../../paths.yaml (paths.py)."""

import os

from water_core.config import AFRICA, SOUTH_AMERICA

AP_CLASSES = ("tap", "hand_pump", "open_well", "other")  # access-point classes (access.capacity_class)
INFRA = ("water_tower", "storage_tank", "reservoir_covered", "water_works", "reservoir", "spring_box")
TYPES = (*AP_CLASSES, *INFRA)  # model type codes (chunk files), also the tie-break order
INF_COUNTED = ("water_tower", "storage_tank", "reservoir_covered", "water_works")  # map counts: not open reservoirs
AS_CLASS = {"spring_box": "other"}  # spring boxes are modelled as access points of class other
# per class: radius (m), capacity (people), enabled. Access points: Sphere capacities, 500 m. Infrastructure:
# placeholders (assumptions, not Sphere); open reservoirs (mostly dams, ponds) off by default.
ASSUMPTIONS = {
    "tap": (500, 250, True), "hand_pump": (500, 500, True), "open_well": (500, 400, True), "other": (500, 250, True),
    "water_tower": (2000, 2000, True), "storage_tank": (1000, 500, True), "reservoir_covered": (2000, 5000, True),
    "water_works": (5000, 50000, True), "reservoir": (2000, 5000, False),
}  # fmt: skip
SCENARIOS = ("all", "excl_nf")  # every kept point; without availability == non_functional
# hybrid model (hybrid.py). Walk: JMP basic = <= 30 min round trip incl. queuing; 4 km/h (loaded return trip, below
# the 5 km/h of MAP's walking friction surface), 5 min queuing, 1.3 path detour over the straight line: 641 m; far:
# 5 km/h, no queue, 1.2 detour: 1,042 m
WALK = {"round_trip_min": 30, "queue_min": 5, "speed_kmh": 4.0, "detour": 1.3}
WALK_FAR = {"round_trip_min": 30, "queue_min": 0, "speed_kmh": 5.0, "detour": 1.2}
# scenario: (unknown functionality / JMP class: None estimated from the records stating one, 1 counted as functional
# and improved, 0 counted as neither; walk). upper / lower bracket the point component.
HYBRID_SCENARIOS = {"main": (None, WALK), "upper": (1.0, WALK_FAR), "lower": (0.0, WALK)}
SHRINK = 50  # pseudo-records pulling a country's functional / improved rate to the class-wide one
ROUNDS = 3  # allocation rounds: unmet demand offered again to points with spare capacity
DOWNSCALE_TOLERANCE = 1.25  # downscale.py: steepness range = fits within 1.25 x the best RMSE of JMP's urban / rural
BANDS = (100, 250, 500, 1000, 2000, 5000, 10000)  # m, distance bands to the nearest access point / facility
POP_RES = 9  # H3 cells of the population (model units and chunk files)
CHUNK_RES = 3  # H3 parents of the chunk files (chunks/<id>.bin.gz)
HEX = {4: (0, 5), 5: (6, 7), 6: (8, 8)}  # H3 resolution: min, max zoom of hex.pmtiles (the finest: stats table)
# the access models run one batch of countries at a time (memory: <= ~16 M population cells each), the rest of the
# world last; the points' capacity is not shared across batches
BATCHES = (
    AFRICA, SOUTH_AMERICA,
    frozenset("US CA MX GT BZ SV HN NI CR PA CU JM HT DO PR BS TT BB LC VC GD AG DM KN AW CW SX BQ MF BL GP MQ KY TC VG "
              "VI AI MS BM GL PM".split()),  # North and Central America, Caribbean
    frozenset("AL AD AT BY BE BA BG HR CY CZ DK EE FI FR DE GR HU IS IE IT XK LV LI LT LU MT MD MC ME NL MK NO PL PT RO "
              "SM RS SK SI ES SE CH UA GB VA FO GI GG JE IM AX SJ".split()),  # Europe (without Russia, Turkey)
    frozenset("IN PK BD NP LK BT MV AF".split()),  # South Asia
)  # fmt: skip
RECENT_YEARS = 5  # observed within: recent
WINDOW = 3600  # HRSL pixels per work unit (1 degree): ~0.6 GB peak per worker in dense windows
WORKERS = int(os.environ.get("UI_WORKERS", 4))  # processes of the HRSL pass and population tiles, KD-tree threads
GDAL_CACHE_MB = 256  # GDAL block cache per process (GDAL's default, 5% of RAM, is per worker)
GRID = {"3s": 3, "30s": 30}  # density grids of the population layer, in HRSL pixels
POP_ZOOMS = {"30s": (3, 8), "3s": (9, 11)}  # population.pmtiles zooms drawn from each grid
SMOD_ZOOMS = {"smod": (3, 8)}  # smod.pmtiles (1 km classes; the map overzooms beyond)
AVAILABILITY = ("functional", "seasonal", "non_functional", "undetermined", "conflicting")
JMP = ("improved", "unimproved", "surface_water", "undetermined", "conflicting")
