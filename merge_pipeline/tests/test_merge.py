"""Cross-source matching on synthetic records along the equator."""

import geopandas as gpd
import numpy as np
import pandas as pd

from merge_pipeline import match
from water_core.dedup import EARTH_M
from water_core.drinking_water import FeatureType
from water_core.schema import DrinkingWater

DEG = 180 / (np.pi * EARTH_M)  # degrees per metre on the equator
SOURCES = ["osm", "wpdx", "mwater"]


def frame(rows):
    """rows: (feature_id, feature_type, metres east[, observed[, duplicate_of, dup_rule]]); one dataset per source."""
    rows = [(*r, None, None, None)[:6] for r in rows]
    fid, ft, x, obs, dup, rule = map(list, zip(*rows, strict=True))
    lon = np.array(x, float) * DEG
    gdf = gpd.GeoDataFrame({
        **{c.name: "undetermined" for c in DrinkingWater.columns("attributes")},
        "feature_id": fid, "source": [f.split(":")[0] for f in fid], "feature_type": ft,
        "layer": [FeatureType(t).layer.value for t in ft], "name": None, "observed": obs, "evidence": None,
        "country": "KE", "region": "KE-01", "lon": lon, "lat": 0.0, "included": True, "reason": None,
        "duplicate_of": dup, "dup_rule": rule, "raw": "{}",
    }, geometry=gpd.points_from_xy(lon, np.zeros(len(lon))), crs=4326)  # fmt: skip
    gdf["kept"] = gdf.duplicate_of.isna()
    return [DrinkingWater.conform(d) for _, d in gdf.groupby("source", sort=False)]


def merge(rows, near_m=10, candidate_m=50):
    merged, candidates = match.combine(frame(rows), SOURCES, near_m, candidate_m)
    return merged.set_index("feature_id"), candidates


def reps(r):
    return r.duplicate_of.fillna("-").to_dict()


def test_cross_type_within_group_osm_represents():
    r, _ = merge([("wpdx:1", "water_well", 0), ("osm:node/1", "water_point", 4)])
    assert r.duplicate_of["wpdx:1"] == "osm:node/1" and r.dup_rule["wpdx:1"] == "cross_source_near_10m"
    assert pd.isna(r.duplicate_of["osm:node/1"]) and r.kept.to_dict() == {"wpdx:1": False, "osm:node/1": True}


def test_no_match_across_groups_or_within_source():
    r, c = merge([
        ("wpdx:1", "water_well", 0), ("osm:node/1", "water_tower", 2),  # other group
        ("osm:node/2", "water_well", 1000), ("osm:node/3", "water_well", 1003),  # same source: left to its pipeline
    ])  # fmt: skip
    assert r.duplicate_of.isna().all() and c.empty


def test_radius_edges():
    r, c = merge([("osm:node/1", "spring", 0), ("wpdx:1", "spring", 9.99),
                  ("osm:node/2", "spring", 1000), ("wpdx:2", "spring", 1010.01),
                  ("osm:node/3", "spring", 2000), ("wpdx:3", "spring", 2050.01)])  # fmt: skip
    assert r.duplicate_of["wpdx:1"] == "osm:node/1" and pd.isna(r.duplicate_of["wpdx:2"])
    assert c.feature_id_b.tolist() == ["wpdx:2"]  # 50.01 m: not a candidate


def test_agreeing_extras_join_the_star():
    # W1 -3 m- O -6 m- W2, two reports of one well (other days): a three-way cluster; so with days not stated
    for days in (("2012-05-01", "2023-01-09"), (None, None), ("2015", "2015")):
        r, c = merge([("osm:node/1", "water_point", 0), ("wpdx:1", "water_well", -3, days[0]),
                      ("wpdx:2", "water_well", 6, days[1])])  # fmt: skip
        assert reps(r) == {"osm:node/1": "-", "wpdx:1": "osm:node/1", "wpdx:2": "osm:node/1"} and c.empty
        assert r.dup_rule[["wpdx:1", "wpdx:2"]].tolist() == ["cross_source_near_10m", "cross_source_near_10m_extra"]


def test_disagreeing_extras_refused_and_listed():
    # same day (one survey, two points) or another type than the nearest member: W2 stays, listed as a candidate
    for ft, day in (("water_well", "2012-05-01"), ("water_tap", "2023-01-09")):
        r, c = merge([("osm:node/1", "water_point", 0), ("wpdx:1", "water_well", -3, "2012-05-01"),
                      ("wpdx:2", ft, 6, day)])  # fmt: skip
        assert reps(r) == {"osm:node/1": "-", "wpdx:1": "osm:node/1", "wpdx:2": "-"}
        assert c[["feature_id_a", "feature_id_b"]].values.tolist() == [["osm:node/1", "wpdx:2"]]


def test_nearest_representative_wins():
    r, _ = merge([("osm:node/1", "water_well", 0), ("osm:node/2", "water_well", 10), ("wpdx:1", "water_well", 6)])
    assert reps(r) == {"osm:node/1": "-", "osm:node/2": "-", "wpdx:1": "osm:node/2"}


def test_no_chaining_through_members():
    # A -8 m- B -8 m- C: C is 8 m from B, a member, and 16 m from the representative A
    r, c = merge([("osm:node/1", "water_well", 0), ("wpdx:1", "water_well", 8), ("mwater:1", "water_well", 16)])
    assert reps(r) == {"osm:node/1": "-", "wpdx:1": "osm:node/1", "mwater:1": "-"}
    assert c[["feature_id_a", "feature_id_b"]].values.tolist() == [["osm:node/1", "mwater:1"]]


def test_three_sources():
    # mwater:1 joins osm:node/1 (7 m), not via wpdx:1 (3 m, a member); wpdx:2 matches no OSM record and becomes the
    # representative of mwater:2
    r, c = merge([("osm:node/1", "water_well", 0), ("wpdx:1", "water_well", 4), ("mwater:1", "water_point", 7),
                  ("osm:node/2", "water_tap", -9), ("wpdx:2", "spring", 100), ("mwater:2", "spring", 103),
                  ("mwater:3", "water_tower", 6)])  # fmt: skip
    assert reps(r) == {"osm:node/1": "-", "osm:node/2": "-", "wpdx:1": "osm:node/1", "mwater:1": "osm:node/1",
                       "wpdx:2": "-", "mwater:2": "wpdx:2", "mwater:3": "-"}  # fmt: skip
    assert c.empty  # osm:node/2 and the joined records: candidates are pairs of kept records of different sources


def test_within_source_duplicates_repointed_and_nothing_dropped():
    rows = [
        ("osm:node/1", "water_point", 0), ("wpdx:new", "water_well", 3), ("wpdx:x", "water_well", 4, "2019-01-01"),
        ("wpdx:old", "water_well", 3, None, "wpdx:new", "near_5m"), ("mwater:1", "water_tap", 2000),
    ]  # fmt: skip
    r, _ = merge(rows)
    assert len(r) == len(rows)
    assert reps(r) == {"osm:node/1": "-", "wpdx:new": "osm:node/1", "wpdx:x": "osm:node/1",
                       "wpdx:old": "osm:node/1", "mwater:1": "-"}  # fmt: skip
    assert r.dup_rule["wpdx:old"] == "near_5m" and r.kept.tolist() == [True, False, False, False, True]


def test_candidates_between_near_and_candidate_radius():
    r, c = merge([("wpdx:1", "water_tap", 0), ("osm:node/1", "water_tap", 30),
                  ("osm:node/2", "water_tap", 1000), ("wpdx:2", "water_tap", 1060)])  # fmt: skip
    assert r.duplicate_of.isna().all()
    assert c[["feature_id_a", "feature_id_b", "source_a", "source_b"]].values.tolist() == [
        ["osm:node/1", "wpdx:1", "osm", "wpdx"]]  # fmt: skip
    assert np.isclose(c.distance_m[0], 30, atol=1e-3)
