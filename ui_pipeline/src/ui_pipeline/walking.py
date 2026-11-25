"""MAP-FS2019 walking-only: bounded raster Dijkstra, with provably sufficient tile halos.

Vertices are native pixel centres. Edge cost is mean endpoint friction (min/m) times
WGS84 geodesic distance. No diagonal corner cutting through masked/water pixels.
The source pixel starts at zero: this is a ~1 km raster proxy, not a footpath router.
"""

import hashlib
import heapq
import json
import logging
import math
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from pyproj import Geod
from rasterio.windows import Window, from_bounds

ASSET = "projects/malariaatlasproject/assets/accessibility/friction_surface/2019_v5_1_walking_only"
FILENAME = "2019_v5_1_walking_only.tif"
DOWNLOAD_FILENAME = "2020_walking_only_friction_surface.geotiff"
DOWNLOAD_MANIFEST = Path(__file__).with_name("map_walking_2020.json")
THRESHOLD = 15.0
# Published minimum is 0.012; allow float32 roundoff, never assume a larger lower bound.
MIN_FRICTION = 0.01199
MAX_FRICTION = 87.31
TILE = 256
UNKNOWN = 255
FIELDS = ["pop_walk_total", "pop_walk_covered", "pop_walk_uncovered", "pop_walk_unknown"]
DIRECTIONS = [(r, c) for r in (-1, 0, 1) for c in (-1, 0, 1) if r or c]
GEOD = Geod(ellps="WGS84")
log = logging.getLogger(__name__)


def provenance(path: Path) -> dict:
    if path.name == DOWNLOAD_FILENAME:
        record = json.loads(DOWNLOAD_MANIFEST.read_text())
        with path.open("rb") as f:
            checksum = hashlib.file_digest(f, "sha256").hexdigest()
        if checksum != record["sha256"] or path.stat().st_size != record["bytes"]:
            raise ValueError("MAP download differs from verified checksum; inspect its provenance before using it")
        return record
    sidecar = path.with_suffix(".json")
    if not sidecar.is_file():
        raise ValueError(f"Earth Engine export provenance missing: {sidecar}; see ui_pipeline/WALKING.md")
    record = json.loads(sidecar.read_text())
    if record.get("asset") != ASSET:
        raise ValueError("expected MAP 2019_v5_1_walking_only (not motorized friction or healthcare travel time)")
    return record


def eligible(records: pd.DataFrame) -> np.ndarray:
    """Direct collection types from water_core.drinking_water, irrespective of JMP improvement.

    Wells/springs with unstated potability and seasonal/unknown status are included;
    ambiguous fountains need affirmative/conditional drinking-water evidence. All
    infrastructure (including spring boxes), non-functional and explicitly non-potable
    records are excluded. The merged `kept` flag remains authoritative.
    """
    direct = records.feature_type.isin(
        [
            "drinking_water_point",
            "water_point",
            "water_tap",
            "water_well",
            "spring",
            "other_with_drinking_water",
        ]
    )
    fountain = (records.feature_type == "fountain") & records.potable.isin(["yes", "conditional"])
    return (
        records.kept.fillna(False)
        & (records.layer == "access_point")
        & (direct | fountain)
        & ~records.availability.isin(["non_functional", "conflicting"])
        & ~records.potable.isin(["no", "conflicting"])
    ).to_numpy(bool)


def edge_lengths(transform, height: int) -> np.ndarray:
    """Metres for each row and each neighbour on a north-up EPSG:4326 grid."""
    lat = transform.f + (np.arange(height) + 0.5) * transform.e
    lon = np.zeros(height)
    return np.column_stack(
        [GEOD.inv(lon, lat, lon + dc * transform.a, lat + dr * transform.e)[2] for dr, dc in DIRECTIONS]
    )


def halo_pixels(lengths: np.ndarray, threshold=THRESHOLD, minimum=MIN_FRICTION) -> int:
    """Every edge costs >= min_distance * min_friction; a <=T path has at most
    floor(T/min_edge_cost) edges. This many rows/columns plus one includes *every*
    eligible path, even one leaving a core tile and returning. No boundary exchange
    or geographic/administrative clipping of the graph is needed.
    """
    shortest = float(np.nanmin(lengths))
    if shortest <= 0 or minimum <= 0 or not np.isfinite(lengths).all():
        raise ValueError("invalid pixel distances or friction lower bound")
    return math.floor(threshold / (minimum * shortest)) + 1


def accumulated_cost(friction: np.ndarray, sources: np.ndarray, lengths: np.ndarray, threshold=THRESHOLD) -> np.ndarray:
    """Multi-source Dijkstra on an implicit 8-neighbour graph; inf means not reached
    within threshold, including barriers. Only the local tile and heap are allocated.
    NaN/inf/nonpositive friction is impassable. Sources: (row, col) pairs.
    """
    height, width = friction.shape
    valid = np.isfinite(friction) & (friction > 0)
    dist = np.full(friction.shape, np.inf, dtype=np.float64)
    queue = []
    for r, c in np.asarray(sources, dtype=int).reshape(-1, 2):
        if 0 <= r < height and 0 <= c < width and valid[r, c] and dist[r, c] != 0:
            dist[r, c] = 0.0
            queue.append((0.0, int(r), int(c)))
    heapq.heapify(queue)
    while queue:
        cost, r, c = heapq.heappop(queue)
        if cost != dist[r, c]:
            continue
        for k, (dr, dc) in enumerate(DIRECTIONS):
            y, x = r + dr, c + dc
            if not (0 <= y < height and 0 <= x < width) or not valid[y, x]:
                continue
            if dr and dc and not (valid[y, c] and valid[r, x]):
                continue
            new = cost + (float(friction[r, c]) + float(friction[y, x])) * 0.5 * lengths[r, k]
            if new <= threshold and new < dist[y, x]:
                dist[y, x] = new
                heapq.heappush(queue, (new, y, x))
    return dist


def aligned_window(transform, bounds) -> Window:
    w = from_bounds(*bounds, transform)
    c, r = math.floor(w.col_off), math.floor(w.row_off)
    return Window(c, r, math.ceil(w.col_off + w.width) - c, math.ceil(w.row_off + w.height) - r)


def windows(width, height, size=TILE):
    for r in range(0, height, size):
        for c in range(0, width, size):
            yield Window(c, r, min(size, width - c), min(size, height - r))


def expand(win, halo, width, height):
    return Window(win.col_off - halo, win.row_off - halo, win.width + 2 * halo, win.height + 2 * halo).intersection(
        Window(0, 0, width, height)
    )


def inspect(path: Path, bounds) -> dict:
    """Fail closed on wrong product/units/grid or an export cutting off the study area.
    Direct MAP download is checksum-identified; EE exports retain their explicit sidecar.
    Full value-range validation happens window by window before routing.
    """
    if not path.is_file():
        raise ValueError(f"MAP walking friction missing: {path}; see ui_pipeline/WALKING.md")
    record = provenance(path)
    if record.get("band") != "friction" or record.get("units") != "min/m":
        raise ValueError("expected MAP 2019_v5_1_walking_only, friction band, min/m (not healthcare travel time)")
    with rasterio.open(path) as src:
        t = src.transform
        if src.count != 1 or src.dtypes[0] not in ("float32", "float64") or src.crs != rasterio.crs.CRS.from_epsg(4326):
            raise ValueError("friction must be a single floating-point EPSG:4326 GeoTIFF, native grid")
        if t.b or t.d or not np.allclose([t.a, -t.e], [1 / 120, 1 / 120], rtol=0, atol=1e-9):
            raise ValueError("expected north-up native 30-arcsecond MAP grid; do not resample")
        if src.nodata is None:
            raise ValueError("friction must declare nodata (preserve the asset mask)")
        if src.scales != (1.0,) or src.offsets != (0.0,):
            raise ValueError("friction must contain unscaled min/m values")
        native = record.get("transform", [])
        if (
            record.get("crs") not in (None, "EPSG:4326")
            or len(native) != 6
            or not np.allclose([t.a, t.b, t.d, t.e], np.asarray(native)[[0, 1, 3, 4]], rtol=0, atol=1e-10)
        ):
            raise ValueError("sidecar must contain the original Earth Engine projection transform")
        offsets = [(t.c - native[2]) / t.a, (t.f - native[5]) / t.e]
        if not np.allclose(offsets, np.round(offsets), rtol=0, atol=1e-6):
            raise ValueError("export is not aligned to the declared native grid")
        lengths = edge_lengths(t, src.height)
        halo = halo_pixels(lengths)
        core = aligned_window(t, bounds)
        if (
            core.col_off < halo
            or core.row_off < halo
            or core.col_off + core.width + halo > src.width
            or core.row_off + core.height + halo > src.height
        ):
            raise ValueError(f"friction extent must enclose all Africa bounds {list(bounds)} plus {halo} native pixels")
        # Deterministic small-window checks, not a continental cost computation.
        height, width = min(128, int(core.height)), min(128, int(core.width))
        for r in np.linspace(core.row_off, core.row_off + core.height - height, 5).astype(int):
            for c in np.linspace(core.col_off, core.col_off + core.width - width, 5).astype(int):
                win = Window(c, r, width, height)
                validate_values(src.read(1, window=win, masked=True))
        return {
            "halo": halo,
            "core": list(core.flatten()),
            "shape": [src.height, src.width],
            "pixel_degrees": t.a,
            "provenance": record,
        }


def validate_values(values):
    valid = values.compressed()
    if not np.isfinite(valid).all() or (len(valid) and (valid.min() < MIN_FRICTION or valid.max() > MAX_FRICTION)):
        raise ValueError("unmasked friction outside MAP walking min/m range [0.012, 87.3075]; check asset/units/nodata")
