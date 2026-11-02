from shapely.geometry import LineString, Point

from osm_pipeline import regions


def test_polygon_closes_gaps_and_cuts_holes():
    outer = [LineString([(0, 0), (10, 0), (10, 10)]), LineString([(0, 10.1), (0, 0.1)])]  # two gaps
    inner = [LineString([(4, 4), (6, 4), (6, 6), (4, 6), (4, 4)])]
    poly = regions._polygon(outer, inner)
    assert abs(poly.area - (10 * 10 - 4)) < 1
    assert not poly.contains(Point(5, 5))
