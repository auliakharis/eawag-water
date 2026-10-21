"""The pyosmium backend reproduces QuackOSM's geometry and tag rules on a tiny synthetic extract."""

import geopandas as gpd
import osmium
from osmium.osm.mutable import Node, Relation, Way

from osm_pipeline.backends.pyosmium import Pyosmium, polygon_tags
from osm_pipeline.config import Context
from water_core.config import AREAS, Data

SQUARE = [(8.0, 47.0), (8.001, 47.0), (8.001, 47.001), (8.0, 47.001)]


def write_pbf(path):
    w = osmium.SimpleWriter(str(path))
    for i, (x, y) in enumerate(SQUARE + [(x + 0.01, y) for x, y in SQUARE], start=1):
        w.add_node(Node(id=i, location=(x, y)))
    w.add_node(Node(id=100, location=(8.5, 47.5), tags={"amenity": "drinking_water", "source": "survey"}))
    w.add_node(Node(id=101, location=(8.6, 47.5), tags={"amenity": "bench"}))  # not selected
    w.add_way(Way(id=10, nodes=[1, 2, 3, 4, 1], tags={"man_made": "water_tower"}))  # closed, polygon key
    w.add_way(Way(id=11, nodes=[1, 2, 3, 4, 1], tags={"man_made": "water_tap", "area": "no"}))  # area=no: line
    w.add_way(Way(id=12, nodes=[1, 2, 3], tags={"man_made": "water_works"}))  # open: line
    w.add_way(Way(id=13, nodes=[5, 6, 7, 8, 5]))  # untagged member
    w.add_relation(Relation(id=20, members=[("w", 13, "outer")], tags={"type": "multipolygon", "landuse": "reservoir"}))
    w.close()


def test_geometries_and_tags_follow_quackosm(tmp_path):
    pbf, out = tmp_path / "t.osm.pbf", tmp_path / "t.parquet"
    write_pbf(pbf)
    ctx = Context(AREAS["dach"], pbf, Data(tmp_path))
    Pyosmium(ctx).convert(pbf, {"amenity": ["drinking_water"], "man_made": True, "landuse": ["reservoir"]}, out)
    g = gpd.read_parquet(out).set_index("feature_id")
    assert g.geom_type.to_dict() == {
        "node/100": "Point", "way/10": "Polygon", "way/11": "LineString", "way/12": "LineString",
        "relation/20": "Polygon",
    }  # fmt: skip
    assert dict(g.tags["node/100"]) == {"amenity": "drinking_water"}  # metadata tag `source` dropped
    assert dict(g.tags["relation/20"]) == {"landuse": "reservoir", "type": "multipolygon"}  # type restored, sorted


def test_polygon_rules():
    assert polygon_tags({"man_made": "water_tower"})  # denylist key, value not denied
    assert not polygon_tags({"man_made": "pipeline"})  # denied value
    assert polygon_tags({"landuse": "reservoir"})  # `all` key
    assert not polygon_tags({"landuse": "reservoir", "area": "no"})
    assert polygon_tags({"amenity": "fountain"})  # `all` key: a closed fountain way is its basin
    assert not polygon_tags({"highway": "footway"})  # allowlist key with another value
    assert polygon_tags({"highway": "footway", "area": "yes"})
