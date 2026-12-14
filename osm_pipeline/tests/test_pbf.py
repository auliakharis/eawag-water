import json

from osm_pipeline import pbf
from osm_pipeline.tags import Sel as E
from water_core.utils import fingerprint


def test_merge_and_str():
    merged = pbf.merge(
        [E("amenity", frozenset({"a"})), E("amenity", frozenset({"b"})), E("x"), E("x", frozenset({"c"}))]
    )
    assert [pbf.expression(e) for e in merged] == ["nwr/amenity=a,b", "nwr/x"]


def test_covers():
    covers = pbf.covers
    assert covers(E("amenity"), E("amenity", frozenset({"a"})))
    assert covers(E("amenity", frozenset({"a", "b"})), E("amenity", frozenset({"a"})))
    assert not covers(E("amenity", frozenset({"a"})), E("amenity"))
    assert not covers(E("admin_level", frozenset({"2"}), "r"), E("admin_level", frozenset({"2"})))
    assert covers(E("admin_level", frozenset({"2", "4"})), E("admin_level", frozenset({"4"}), "r"))


def test_find_stage_requires_same_source_and_covering_expressions(tmp_path):
    source = tmp_path / "planet-1.osm.pbf"
    source.write_bytes(b"x")
    for name, size, exprs in [
        ("a", 10, [E("amenity"), E("admin_level", frozenset({"2", "4"}), "r")]),
        ("b", 5, [E("amenity")]),
    ]:
        (tmp_path / f"planet-1_stage_{name}.osm.pbf").write_bytes(b"0" * size)
        meta = {"source": fingerprint(source), "expressions": [pbf._to_json(e) for e in exprs]}
        (tmp_path / f"planet-1_stage_{name}.json").write_text(json.dumps(meta))
    find = pbf.find_stage
    assert find(source, [E("amenity", frozenset({"x"}))], tmp_path).name == "planet-1_stage_b.osm.pbf"  # smallest
    assert find(source, [E("admin_level", frozenset({"4"}), "r")], tmp_path).name == "planet-1_stage_a.osm.pbf"
    assert find(source, [E("natural")], tmp_path) is None
    source.write_bytes(b"changed")
    assert find(source, [E("amenity")], tmp_path) is None
