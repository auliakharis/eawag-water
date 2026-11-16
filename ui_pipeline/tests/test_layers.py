"""Hybrid model, JMP per cell, urban calibration and the layer catalogue, on synthetic data."""

import numpy as np
import pandas as pd
import pytest

from ui_pipeline import access, catalog, hybrid, jmp, raster
from ui_pipeline.config import TYPES
from water_core.dedup import M_PER_DEG


def test_reach_of_a_30_minute_round_trip():
    assert hybrid.reach(30, 5, 4.0, 1.3) == pytest.approx(641.03, abs=0.01)
    assert hybrid.reach(30, 0, 5.0, 1.0) == pytest.approx(1250)


def test_allocate_conserves_people_and_capacity():
    rng = np.random.default_rng(1)
    n, m, k = 50, 8, 200
    i, j, w = rng.integers(0, n, k), rng.integers(0, m, k), rng.uniform(0.05, 1, k)
    demand, cap = rng.uniform(0, 300, n), rng.uniform(0, 600, m)
    served = hybrid.allocate(demand, i, j, w, cap)
    assert (served <= demand + 1e-9).all() and (served[np.setdiff1d(np.arange(n), i)] == 0).all()
    assert served.sum() <= cap.sum() + 1e-6


def test_allocate_follows_preference_then_reoffers_spare_capacity():
    # cell 0 (300 people) reaches point 0 (1,000) and point 1 (100); cell 1 (300) only point 1
    i, j, w = np.array([0, 0, 1]), np.array([0, 1, 1]), np.array([1.0, 1.0, 1.0])
    demand, cap = np.array([300.0, 300.0]), np.array([1000.0, 100.0])
    one = hybrid.allocate(demand, i, j, w, cap, rounds=1)
    # round 1: cell 0 asks 3000/11 of point 0 and 300/11 of point 1, which rations both of its cells to 100 / 327.3
    np.testing.assert_allclose(one, [3000 / 11 + 300 / 11 * 100 / (300 / 11 + 300), 300 * 100 / (300 / 11 + 300)])
    served = hybrid.allocate(demand, i, j, w, cap)
    assert served[0] == pytest.approx(300) and served[1] == pytest.approx(one[1])  # the rest offered to point 0


def test_model_splits_off_premises_people():
    # an improved tap (250 people) at 0; cells at 100 m (400 people), 600 m (100) and 2 km (50)
    pts = access.xyz([0.0], [0.0])
    cells = access.xyz(np.array([100, 600, 2000]) / M_PER_DEG, np.zeros(3))
    out = hybrid.model(cells, np.array([400.0, 100, 50]), pts, {"s": np.array([250.0])}, {"s": 641.0})
    assert out["off_s"][:2].sum() == pytest.approx(250) and out["off_s"][2] == 0
    np.testing.assert_allclose(out["off_s"] + out["full_s"] + out["none_s"], [400, 100, 50])
    assert out["none_s"].tolist() == [0, 0, 50]
    # a cell between two taps (capacity 1,000 each) asks more of the nearer one: 100 m vs 500 m
    two = access.xyz(np.array([0, 600]) / M_PER_DEG, np.zeros(2))
    cell = access.xyz(np.array([100]) / M_PER_DEG, np.zeros(1))
    i, j, d = hybrid.pairs(cell, two, 641.0)
    w = hybrid.decay(d, 641.0)
    assert w[j == 0][0] > w[j == 1][0] > 0


def test_supply_uses_stated_status_else_estimates():
    recs = pd.DataFrame({
        "availability": ["functional", "non_functional", "undetermined", "functional", "undetermined"],
        "jmp_class": ["improved", "improved", "improved", "unimproved", "undetermined"],
        "feature_type": ["water_tap"] * 4 + ["water_tower"], "country": "KE"})  # fmt: skip
    code = np.array([TYPES.index(t) for t in ("tap", "tap", "tap", "tap", "water_tower")])
    assert hybrid.supply(recs, code, 1.0).tolist() == [250, 0, 250, 0, 0]
    assert hybrid.supply(recs, code, 0.0).tolist() == [250, 0, 0, 0, 0]
    est = hybrid.supply(recs, code, None)
    assert 0 < est[2] < 250 and est[[0, 1, 3, 4]].tolist() == [250, 0, 0, 0]


def test_rate_shrinks_small_groups_to_their_parent():
    value = pd.Series(["y"] * 90 + ["n"] * 10 + ["y"] * 1 + ["n"] * 1 + ["?"] * 2)
    group = pd.Series(["A"] * 100 + ["B"] * 4)
    r = hybrid.rate(value, {"y": 1.0, "n": 0.0}, [group], k=10)
    assert r[:100].tolist() == [1.0] * 90 + [0.0] * 10
    assert r[-1] == pytest.approx((1 + 10 * 91 / 102) / (2 + 10))  # B: 1 of 2, pulled to the overall 91 / 102


def test_jmp_latest_year_national_values_and_people():
    raw = pd.DataFrame({"iso3": ["KEN", "KEN", "LBY"], "year": [2020, 2024, 2024], "pop_t": [1, 50, 7],
                        "prop_u": [30, 30, 80], "wat_basal_t": [50, 60, 96], "wat_basal_u": [80, 85, -999],
                        "wat_basal_r": [40, 50, None]})  # fmt: skip
    t = jmp.latest(raw)
    assert t.index.tolist() == ["KE", "LY"] and t.loc["KE", "year"] == 2024 and np.isnan(t.loc["LY", "basal_u"])
    assert jmp.total_only(t, "basal") == ["LY"]
    np.testing.assert_allclose(jmp.national(t, np.array(["KE", "LY", "XX"]), "basal"), [0.60, 0.96, np.nan])
    people = jmp.people(t, ["basal"])
    assert people.loc["KE", "jmp_pop"] == 50_000 and people.loc["KE", "jmp_basal_u"] == pytest.approx(15_000 * 0.85)
    assert people.loc["LY", "jmp_pop_u"] == 0 and people.loc["LY", "jmp_basal"] == pytest.approx(6720)  # no split


def test_smod_classes_get_palette_indices():
    assert raster.SMOD_INDEX[[30, 23, 11, 10, 0]].tolist() == [1, 2, 7, 0, 0]
    assert len(raster.SMOD_PALETTE) == 3 * (1 + len(raster.SMOD))


def test_catalogue_layers_are_data_or_models_with_valid_levels():
    ramps = {catalog.SEQ: 6, catalog.DIV: 7}
    ids = [layer["id"] for layer in catalog.LAYERS]
    assert len(ids) == len(set(ids))
    for layer in catalog.LAYERS:
        assert layer["kind"] in ("data", "model")
        assert set(layer.get("inputs", [])) <= set(ids) and (layer["kind"] == "model") == bool(layer.get("inputs"))
        assert layer.get("compare") in (None, *[m["id"] for m in layer["metrics"]])
        assert any(layer["level"] in m["levels"] for m in layer["metrics"]), layer["id"]
        for m in layer["metrics"]:
            assert set(m["levels"]) <= {"native", "hex", "adm1", "countries"}
            assert ("native" in m["levels"]) <= ("native" in layer), (layer["id"], m["id"])
            if "num" in m:
                assert len(m["stops"]) == ramps[m["ramp"]] and m["stops"] == sorted(m["stops"]), (layer["id"], m["id"])
    jmp_layer = next(layer for layer in catalog.LAYERS if layer["id"] == "jmp")
    assert all(m["levels"] == ["countries"] for m in jmp_layer["metrics"])  # national data: no finer units
    assert "pop_ghs" in catalog.used() and not any(f.startswith("jmp_") for f in catalog.hex_fields())


def test_downscaling_keeps_national_means_and_recovers_the_steepness():
    from scipy.special import expit

    from ui_pipeline import downscale

    rng = np.random.default_rng(3)
    n, countries = 6000, np.array(["A", "B", "C"])
    country = countries[rng.integers(0, 3, n)]
    z, pop = rng.uniform(0, 4, n), rng.uniform(1, 100, n)
    level = pd.Series({"A": -5.0, "B": -3.0, "C": -4.0})
    true = expit(level.reindex(country).to_numpy() + 1.5 * z)  # truth: steepness 1.5
    df = pd.DataFrame({"c": country, "p": true * pop, "pop": pop, "z": z})
    nat = 100 * df.groupby("c").p.sum() / df.groupby("c")["pop"].sum()
    prop_u = pd.Series({"A": 30.0, "B": 50.0, "C": 40.0})
    binned = downscale.bins(z, pop, country, prop_u)
    urb = binned.groupby(["country", "urban"])["pop"].sum()
    # JMP's urban / rural: the true shares of the densest cells holding prop_u, and of the rest
    d = df.assign(zr=np.round(z, 2)).merge(
        binned[["country", "z", "urban"]], left_on=["c", "zr"], right_on=["country", "z"]
    )
    ur = d.groupby(["c", "urban"]).apply(lambda g: 100 * g.p.sum() / g["pop"].sum(), include_groups=False).unstack()
    jmp_table = pd.DataFrame({"imp_prem_t": nat, "imp_prem_u": ur[True], "imp_prem_r": ur[False]})
    fit = downscale.fit(binned, jmp_table)
    assert fit.b == pytest.approx(1.5, abs=0.15) and fit.b_lo <= fit.b <= fit.b_hi and fit.rmse < fit.rmse_flat
    assert urb.sum() == pytest.approx(pop.sum())
    for b in (0.0, fit.b_lo, fit.b_hi):
        got = (
            pd.Series(downscale.shares(b, z, pop, country, nat) * pop).groupby(country).sum()
            / df.groupby("c")["pop"].sum()
        )
        np.testing.assert_allclose(100 * got.to_numpy(), nat.to_numpy(), atol=1e-6)
    assert np.isnan(downscale.shares(1.0, z[:2], pop[:2], np.array(["A", "X"]), nat)[1])
