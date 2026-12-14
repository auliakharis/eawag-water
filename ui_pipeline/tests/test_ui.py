"""Access model, capacity classes, stats rollups and the PMTiles tile ids, on synthetic data."""

import gzip

import h3.api.basic_int as h3
import numpy as np
import pandas as pd

from ui_pipeline import access, aggregate, pipeline, pmtiles
from ui_pipeline.config import BANDS, SCENARIOS, TYPES
from water_core.dedup import M_PER_DEG


def test_capacity_classes_and_types():
    p = pd.DataFrame(
        [("water_tap", "borehole", "undetermined"), ("water_well", "borehole", "undetermined"),
         ("water_well", "protected_well", "A.4;A.11"), ("water_well", "unprotected_well", "undetermined"),
         ("water_well", "undetermined", "undetermined"), ("spring", "protected_spring", "undetermined"),
         ("water_point", "undetermined", "A.11")],
        columns=["feature_type", "jmp_source", "who_abstraction"],
    )  # fmt: skip
    assert access.capacity_class(p).tolist() == ["tap", "hand_pump", "hand_pump", "open_well", "other", "other",
                                                 "hand_pump"]  # fmt: skip
    p["layer"] = "access_point"
    infra = pd.DataFrame({"feature_type": ["water_tower", "spring_box", "reservoir"], "jmp_source": None,
                          "who_abstraction": None, "layer": "infrastructure"})  # fmt: skip
    code = access.type_code(pd.concat([p, infra], ignore_index=True))
    assert [TYPES[c] for c in code[-3:]] == ["water_tower", "spring_box", "reservoir"]
    np.testing.assert_array_equal(access.capacity(code), [250, 500, 500, 400, 250, 250, 500, 2000, 250, np.nan])


def test_nearest_per_type_radius_and_ties():
    # a tap (500 m) at 0, a water tower (2,000 m) at 0.02 degrees, a second tap at the tower's place
    pts = access.xyz([0, 0.02, 0.02], [0, 0, 0])
    code = np.array([TYPES.index("tap"), TYPES.index("water_tower"), TYPES.index("tap")])
    radius = access.params()[0]
    m = np.array([0, 499, 501, 0.02 * M_PER_DEG - 100, 0.02 * M_PER_DEG + 1999, 0.02 * M_PER_DEG + 2001])
    cells = access.xyz(m / M_PER_DEG, np.zeros(len(m)))
    use = np.ones(3, bool)
    assert access.nearest(cells, pts, code, use, radius).tolist() == [0, 0, 1, 2, 1, -1]  # tie: the tap (lower code)
    assert access.nearest(cells, pts, code, np.array([True, True, False]), radius).tolist() == [0, 0, 1, 1, 1, -1]
    assert access.nearest(cells, pts, code, np.zeros(3, bool), radius).tolist() == [-1] * 6


def test_served_caps_and_spreads_proportionally():
    pop = np.array([300.0, 100.0, 50.0, 80.0])
    point = np.array([0, 0, 1, -1])
    out = access.served(pop, point, np.array([250.0, 400.0]))
    np.testing.assert_allclose(out, [187.5, 62.5, 50, 0])  # point 0: 400 people for 250 places
    assert out.sum() <= pop[point >= 0].sum()


def test_model_infrastructure_takes_the_rest():
    # a tap (250 people) and a storage tank (500 people, 1,000 m) 300 m away; 3 cells of 200 people near both
    pts = access.xyz(np.array([0, 300]) / M_PER_DEG, [0, 0])
    code = np.array([TYPES.index("tap"), TYPES.index("storage_tank")])
    cells = access.xyz(np.array([90, 150, 900]) / M_PER_DEG, [0, 0, 0])  # the third: only the tank in reach
    out = access.model(cells, np.full(3, 200.0), pts, code, np.ones(2, bool))
    np.testing.assert_allclose(out["within_ap"], [200, 200, 0])
    np.testing.assert_allclose(out["served_ap"], [125, 125, 0])
    np.testing.assert_allclose(out["within_inf"], [75, 75, 200])
    np.testing.assert_allclose(out["served_inf"], [75, 75, 200])  # 350 asked of 500
    assert out["band_ap"].tolist() == [0, 1, 3] and out["band_inf"].tolist() == [1, 1, 3]  # bands 100, 250, 1000 m
    off = access.model(cells, np.full(3, 200.0), pts, code, np.array([True, False]))
    assert off["within_inf"].sum() == 0


def test_parent_and_keys_match_h3():
    cells = [h3.latlng_to_cell(a, b, 9) for a, b in [(0.3, 30.1), (-33.9, 18.4), (36.8, 10.2), (5.6, -0.2)]]
    for res in (3, 4, 6):
        assert aggregate.parent(cells, res).tolist() == [h3.cell_to_parent(c, res) for c in cells]
    assert pipeline.keys(cells).tolist() == [(c >> 18) & 0x3FFFF for c in cells]


def synthetic(n=400, seed=0):
    rng = np.random.default_rng(seed)
    lat, lon = rng.uniform(-1, 1, n), rng.uniform(30, 32, n)
    units = pd.DataFrame({"cell": [h3.latlng_to_cell(a, b, 9) for a, b in zip(lat, lon, strict=True)],
                          "region": rng.integers(0, 3, n)})  # fmt: skip
    pop = rng.uniform(0, 500, n)
    fields = {"pop": pop} | {f"pop_{k}_{s}": pop * rng.uniform(0, 0.5) for s in SCENARIOS
                             for k in ("within_ap", "served_ap", "within_inf", "served_inf")}  # fmt: skip
    points = pd.DataFrame({"lat": rng.uniform(-1, 1, 20), "lon": rng.uniform(30, 32, 20), "source": "osm",
                           "layer": rng.choice(["access_point", "infrastructure"], 20, p=[0.8, 0.2]),
                           "feature_type": "water_tower",
                           "availability": rng.choice(["functional", "non_functional", "undetermined"], 20),
                           "jmp_class": "improved", "observed": rng.choice(["2025-01-02", "2015", None], 20),
                           "photo_check": rng.choice(["verified", "flagged", None], 20)})  # fmt: skip
    region = rng.integers(0, 3, 20)
    bands = {f"{k}_{s}": rng.integers(0, len(BANDS) + 1, n) for s in SCENARIOS for k in ("ap", "inf")}
    extra = pd.DataFrame({"cell": aggregate.parent(units.cell[:5], 6), "region": units.region[:5], "pop_ghs": 1.0})
    extra.loc[0, "region"] = (extra.region[0] + 1) % 3  # maybe a (cell, region) without HRSL population
    t = aggregate.table(aggregate.unit_sums(units, fields, bands), points, region,
                        aggregate.counts(points, ["osm"], "2021-11-01"), extra.groupby(["cell", "region"]).sum())  # fmt: skip
    return pop, points, t, bands


def test_rollups_add_up_to_the_totals():
    pop, points, t, bands = synthetic()
    total = t.sum()
    ap = points.layer == "access_point"
    assert total["n"] == ap.sum() and total["n_inf_water_tower"] == (~ap).sum()
    assert np.isclose(total["pop"], pop.sum()) and total["pop_ghs"] == 5
    assert (
        total["n_ok_all"] == ap.sum()
        and total["n_ok_excl_nf"] == (ap & (points.availability != "non_functional")).sum()
    )
    for i, m in enumerate(BANDS):
        assert np.isclose(total[f"pop_d{m}_inf_all"], pop[bands["inf_all"] == i].sum())
    reg, cell = t.index.get_level_values("region"), t.index.get_level_values("cell")
    country = np.array(["KE", "KE", "UG"])[reg]
    for parts in [aggregate.rollup(t, reg), aggregate.rollup(t, country)] + [
        aggregate.rollup(t, aggregate.parent(cell, r)) for r in (4, 5, 6)
    ]:
        pd.testing.assert_series_equal(parts.sum(), total, check_names=False)
    assert total["n_recent"] == (ap & (points.observed == "2025-01-02")).sum()
    assert total["n_av_non_functional"] + total["n_av_functional"] + total["n_av_undetermined"] == ap.sum()
    assert total["n_inf_nf_water_tower"] == (~ap & (points.availability == "non_functional")).sum()


def test_tile_ids_and_directory():
    assert [pmtiles.tile_id(*t) for t in [(0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0), (2, 0, 0)]] == [
        0, 1, 2, 3, 4, 5]  # fmt: skip
    ids = {pmtiles.tile_id(3, x, y) for x in range(8) for y in range(8)}
    assert ids == set(range(21, 85))
    raw = gzip.decompress(pmtiles.directory([(5, 0, 10, 1), (7, 10, 4, 1), (9, 99, 1, 1)]))
    assert list(raw) == [3, 5, 2, 2, 1, 1, 1, 10, 4, 1, 1, 0, 100]
