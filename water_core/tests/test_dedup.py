import geopandas as gpd
import numpy as np
from shapely.geometry import Point, box

from water_core import dedup

X, Y = 4_210_000, 2_680_000  # metres in EPSG:3035 (ETRS89-LAEA), near Zürich


def frame(rows, x0=X, y0=Y, crs="EPSG:3035"):
    ids, types, geoms = zip(*rows, strict=True)
    gdf = gpd.GeoDataFrame({"feature_id": ids, "feature_type": types, "raw": ["{}"] * len(ids)}, geometry=list(geoms))
    return gdf.set_crs(crs).to_crs(4326)


def test_contained_and_near():
    g = frame([
        ("way/site", "water_works", box(X, Y, X + 100, Y + 100)),
        ("node/in_site", "water_works", Point(X + 50, Y + 50)),
        ("node/tap", "water_tap", Point(X + 500, Y)),
        ("node/tap_3m", "water_tap", Point(X + 503, Y)),
        ("node/tap_far", "water_tap", Point(X + 900, Y)),
        ("node/other_type", "water_tower", Point(X + 50, Y + 60)),  # inside the site, different type
    ])  # fmt: skip
    r = dedup.find(g, [dedup.Contained(), dedup.Near(5)]).set_index(g.feature_id)
    assert r.loc["node/in_site", ["duplicate_of", "dup_rule"]].tolist() == ["way/site", "contained"]
    assert {r.duplicate_of["node/tap"], r.duplicate_of["node/tap_3m"]} - {None} <= {"node/tap", "node/tap_3m"}
    assert r.duplicate_of[["way/site", "node/tap_far", "node/other_type"]].isna().all()


def test_nested_area_merges_into_larger():
    g = frame([
        ("way/camp_site", "other", box(X, Y, X + 200, Y + 200)),
        ("way/pitch", "other", box(X + 10, Y + 10, X + 20, Y + 20)),
    ])  # fmt: skip
    r = dedup.find(g, [dedup.Overlap(0.5)])
    assert r.duplicate_of.tolist() == [None, "way/camp_site"]


def test_representative_independent_of_row_order():
    # several clusters, best record last in each, so sorting reorders rows across clusters
    rows = []
    for k in range(3):
        x = X + 1000 * k
        rows += [
            (f"node/{k}a", "t", Point(x + 5, Y + 5)),
            (f"node/{k}b", "t", Point(x + 6, Y + 6)),
            (f"way/{k}", "t", box(x, Y, x + 20, Y + 20)),
        ]
    r = dedup.find(frame(rows), [dedup.Contained(), dedup.Near(5)])
    assert r.duplicate_of.tolist() == [d for k in range(3) for d in (f"way/{k}", f"way/{k}", None)]


def test_near_is_geodesic_at_high_latitude():
    # 4 m and 6 m apart east-west at 70°N, where a degree of longitude is only ~38 km
    lon = 25.0
    dlon = 1 / (dedup.M_PER_DEG * np.cos(np.radians(70)))  # one metre
    g = gpd.GeoDataFrame(
        {"feature_id": ["node/a", "node/b", "node/c"], "feature_type": "t", "raw": "{}"},
        geometry=[Point(lon, 70), Point(lon + 4 * dlon, 70), Point(lon + 10 * dlon, 70)], crs=4326,
    )  # fmt: skip
    r = dedup.find(g, [dedup.Near(5)])
    assert r.duplicate_of.tolist() == [None, "node/a", None]  # a tie: the smallest id represents
    assert np.isclose(dedup.haversine_m(lon, 70, lon + 4 * dlon, 70), 4, rtol=1e-3)
