import geopandas as gpd
from shapely.geometry import Point, box

from water_core import regions


def test_assign_takes_first_region_and_leaves_outside_empty():
    reg = gpd.GeoDataFrame(
        {"iso": ["AA-1", "AA-2", "BB"], "country": ["AA", "AA", "BB"]},
        geometry=[box(0, 0, 1, 1), box(0.5, 0, 2, 1), box(5, 5, 6, 6)], crs=4326,
    )  # fmt: skip
    pts = gpd.GeoSeries([Point(0.2, 0.5), Point(0.7, 0.5), Point(5.1, 5.1), Point(9, 9), None, Point()], crs=4326)
    r = regions.assign(pts, reg)
    assert r.region[:3].tolist() == ["AA-1", "AA-1", "BB"]
    assert r.country[:3].tolist() == ["AA", "AA", "BB"]
    assert r.iloc[3:].isna().all().all()  # outside, missing, empty
