"""pyosmium backend: libosmium assembles linestrings and multipolygons; shapely finishes them in batches.

It reproduces QuackOSM's output: the same tag filter, relations of type multipolygon or boundary, the same
closed-way rule (`way_polygon_features.json`, copied from QuackOSM, Apache-2.0) and the same tags (GDAL metadata
tags removed). Rings are classified geometrically, so an outer ring inside another becomes a hole.
"""

import json
import logging
from pathlib import Path

import numpy as np
import osmium
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from . import ROW_GROUP, ParquetBackend, TagsFilter

log = logging.getLogger(__name__)

_RULES = json.loads(Path(__file__).with_name("way_polygon_features.json").read_text())
POLYGON_KEYS = frozenset(_RULES["all"])
ALLOW = {k: frozenset(v) for k, v in _RULES["allowlist"].items()}
DENY = {k: frozenset(v) for k, v in _RULES["denylist"].items()}
METADATA = frozenset({"area", "created_by", "converted_by", "source", "time", "ele", "note", "todo", "fixme", "FIXME"})
GEO = {
    "version": "1.0.0",
    "primary_column": "geometry",
    "columns": {"geometry": {"encoding": "WKB", "geometry_types": []}},
}
SCHEMA = pa.schema(
    [("feature_id", pa.string()), ("tags", pa.map_(pa.string(), pa.string())), ("geometry", pa.binary())],
    metadata={b"geo": json.dumps(GEO).encode()},
)


def polygon_tags(tags: dict[str, str]) -> bool:
    """Whether a closed way with these tags is an area."""
    area = tags.get("area")
    if area == "no":
        return False
    return (
        area == "yes"
        or not POLYGON_KEYS.isdisjoint(tags)
        or any(tags.get(k) in v for k, v in ALLOW.items())
        or any(k in tags and tags[k] not in v for k, v in DENY.items())
    )


def output_tags(tags: dict[str, str]) -> dict[str, str]:
    """Tags sorted by key, without GDAL's metadata tags."""
    return {k: tags[k] for k in sorted(tags) if k not in METADATA and not k.startswith("openGeoDB:")}


def _points(coords) -> np.ndarray:
    return shapely.points(np.asarray(coords))


def _ways(rows) -> np.ndarray:
    """Linestrings; closed ones with polygon tags and >= 4 distinct points become polygons."""
    wkb, poly_tags = zip(*rows, strict=True)
    geoms = shapely.from_wkb(wkb)
    closed = shapely.is_closed(geoms) & np.asarray(poly_tags, bool)
    closed[closed] &= shapely.get_num_coordinates(shapely.remove_repeated_points(geoms[closed])) >= 4
    if closed.any():
        coords, idx = shapely.get_coordinates(geoms[closed], return_index=True)
        geoms[closed] = shapely.polygons(shapely.linearrings(coords, indices=idx))
    return geoms


def _areas(wkb) -> np.ndarray:
    geoms = shapely.from_wkb(wkb)
    single = shapely.get_num_geometries(geoms) == 1
    geoms[single] = shapely.get_geometry(geoms[single], 0)
    return geoms


BUILD = {"point": _points, "way": _ways, "area": _areas}


class _Writer:
    """Buffers rows per geometry kind and writes each full buffer as a row group."""

    def __init__(self, path: Path):
        self.out = pq.ParquetWriter(path, SCHEMA, compression="zstd")
        self.rows: dict[str, list] = {kind: [] for kind in BUILD}

    def add(self, kind: str, feature_id: str, tags: dict[str, str], geometry) -> None:
        self.rows[kind].append((feature_id, tags, geometry))
        if len(self.rows[kind]) >= ROW_GROUP:
            self.flush(kind)

    def flush(self, kind: str) -> None:
        if self.rows[kind]:
            ids, tags, raw = zip(*self.rows[kind], strict=True)
            geoms = shapely.to_wkb(BUILD[kind](raw))
            self.out.write_table(pa.table([list(ids), [list(t.items()) for t in tags], geoms], schema=SCHEMA))
        self.rows[kind] = []

    def close(self) -> None:
        for kind in BUILD:
            self.flush(kind)
        self.out.close()


class Pyosmium(ParquetBackend):
    name = "pyosmium"

    def convert(self, source: Path, tags_filter: TagsFilter, out: Path) -> None:
        want = [(k, None if v is True else frozenset(v)) for k, v in tags_filter.items()]
        factory, writer, failed = osmium.geom.WKBFactory(), _Writer(out), 0
        # libosmium drops `type` from relation areas
        relation_type = {
            r.id: r.tags["type"]
            for r in osmium.FileProcessor(str(source), osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("type"))
        }
        objects = (
            osmium.FileProcessor(str(source))
            .with_locations()
            .with_areas()
            .with_filter(osmium.filter.EmptyTagFilter())
            .with_filter(osmium.filter.KeyFilter(*tags_filter))
        )
        for o in objects:
            tags = dict(o.tags)
            if not any((v := tags.get(k)) is not None and (vals is None or v in vals) for k, vals in want):
                continue
            try:
                if o.is_node() and o.location.valid():
                    writer.add("point", f"node/{o.id}", output_tags(tags), (o.location.lon, o.location.lat))
                elif o.is_way():
                    line = factory.create_linestring(o, osmium.geom.use_nodes.ALL)
                    writer.add("way", f"way/{o.id}", output_tags(tags), (line, polygon_tags(tags)))
                elif o.is_area() and not o.from_way():  # closed ways are handled as ways
                    tags["type"] = relation_type.get(o.orig_id(), "multipolygon")
                    writer.add("area", f"relation/{o.orig_id()}", output_tags(tags), factory.create_multipolygon(o))
            except (RuntimeError, osmium.InvalidLocationError):  # missing nodes, unclosable rings
                failed += 1
        writer.close()
        if failed:
            log.info("%d objects without a buildable geometry skipped", failed)
