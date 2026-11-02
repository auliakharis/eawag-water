"""Odd inputs must be handled, not crash a long cluster job."""

import geopandas as gpd
from shapely.geometry import Point, Polygon, box

from osm_pipeline import check, pipeline
from osm_pipeline.categories.drinking_water import CATEGORY
from osm_pipeline.config import Context
from osm_pipeline.rules import Category, TypeRule
from osm_pipeline.tags import normalise, observed, sel
from water_core import dedup, regions
from water_core.config import AREAS, Data
from water_core.drinking_water import FeatureType


def raw(rows):
    ids, tags, geoms = zip(*rows, strict=True)
    return gpd.GeoDataFrame({"feature_id": list(ids), "tags": list(tags)}, geometry=list(geoms), crs=4326)


def test_normalise_drops_non_string_tags():
    assert normalise({"amenity": "Drinking_Water", "x": None, 3: "y", "ele": 4}) == {"amenity": "drinking_water"}


def test_observed_takes_the_latest_iso_date():
    assert observed({"check_date": "2021-05", "survey:date": "04.11.2023;2022-11-04"}) == "2022-11-04"
    assert observed({"check_date": "May 2020"}) is None and observed({}) is None


def test_classify_isolates_rule_errors():
    def broken(tags, ft):
        if tags.get("boom"):
            raise KeyError("boom")

    cat = Category("t", CATEGORY.table, [TypeRule(FeatureType.fountain, (sel("amenity", "fountain"),))], [broken])
    out, errors = pipeline.classify(
        raw([("node/1", {"amenity": "fountain"}, Point(0, 0)), ("node/2", {"amenity": "fountain", "boom": "1"}, Point(1, 1))]),
        cat,
    )  # fmt: skip
    assert out.feature_id.tolist() == ["osm:node/1"]
    assert errors == [("osm:node/2", "KeyError('boom')")]


def test_classify_all_without_batches_gives_empty_frame():
    out, errors = pipeline.classify_all([], CATEGORY)
    assert len(out) == 0 and errors == [] and {"feature_type", "included", "raw", "observed"} <= set(out.columns)


def test_dedup_and_assign_tolerate_missing_and_empty_geometries():
    g = gpd.GeoDataFrame(
        {"feature_id": ["n/1", "n/2", "n/3", "w/4"], "feature_type": "t", "raw": "{}"},
        geometry=[Point(8, 47), None, Point(), Polygon()], crs=4326,
    )  # fmt: skip
    r = dedup.find(g, [dedup.Contained(), dedup.Overlap(), dedup.Near(5)])
    assert r.duplicate_of.isna().all()
    reg = gpd.GeoDataFrame({"iso": ["CH-ZH"], "country": ["CH"]}, geometry=[box(7, 46, 9, 48)], crs=4326)
    assert regions.assign(g.geometry.representative_point(), reg).region.notna().tolist() == [True, False, False, False]


def test_preflight_reports_missing_inputs(tmp_path):
    ctx = Context(AREAS["dach"], tmp_path / "missing.osm.pbf", Data(tmp_path / "data"))
    issues = check.problems(ctx, "extract")
    assert any("source" in i for i in issues) and any("land polygons" in i for i in issues)
    assert ctx.cache.is_dir()  # folders are created, not reported
