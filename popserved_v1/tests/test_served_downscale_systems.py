import numpy as np
import pandas as pd
import pytest

from popserved import downscale, served, systems


def toy_estimates():
    return pd.DataFrame({
        "iso3": ["AAA"], "year": [2024], "pop_t": [1000.0], "prop_u": [40.0],
        "wat_sm_u": [60.0], "wat_basal_u": [90.0], "wat_lim_u": [5.0], "wat_unimp_u": [4.0], "wat_ns_u": [1.0],
        "wat_sm_r": [20.0], "wat_basal_r": [50.0], "wat_lim_r": [20.0], "wat_unimp_r": [20.0], "wat_ns_r": [10.0],
        "wat_sm_t": [36.0], "wat_basal_t": [66.0], "wat_lim_t": [14.0], "wat_unimp_t": [13.6], "wat_ns_t": [6.4],
    })


def test_population_served_counts_and_ladder():
    ps = served.population_served(toy_estimates())
    u = ps[(ps.area == "urban")].set_index("indicator")
    assert u.loc["safely_managed", "population"] == pytest.approx(0.6 * 400_000)
    assert u.loc["basic", "pct"] == pytest.approx(30.0)
    assert served.check_ladders(ps).empty


def test_regions_keyed_on_grouping_and_name():
    # the same region name in two groupings, with different members (populations)
    agg = pd.DataFrame({"grouping": ["region_sdg", "region_unicef_programme"], "region": ["LAC", "LAC"],
                        "year": [2024, 2024], "pop_t": [1e6, 9e5], "pop_u": [6e5, 5e5],
                        "wat_ns_t": [2.0, 3.0], "wat_ns_u": [1.0, 1.0], "wat_ns_r": [3.5, 5.5]})
    ps = served.population_served_regions(agg)
    assert not ps.duplicated(["grouping", "region", "year", "area", "service", "indicator"]).any()
    t = ps[ps.area == "total"].set_index("grouping")
    assert t.loc["region_sdg", "population"] == pytest.approx(0.02 * 1e6)
    assert t.loc["region_unicef_programme", "population"] == pytest.approx(0.03 * 9e5)
    assert list(ps.columns[:2]) == ["region", "year"] and ps.columns[-1] == "grouping"


def test_ipf_matches_margins():
    rng = np.random.default_rng(0)
    seed = rng.uniform(0.1, 2, size=(5, 2, 4))
    nza = rng.uniform(100, 1000, size=(5, 2))
    shares = rng.dirichlet(np.ones(4), size=2)
    margin_ak = shares * nza.sum(axis=0)[:, None]
    x = downscale.ipf(seed, nza, margin_ak)
    assert np.allclose(x.sum(axis=2), nza, rtol=1e-6)
    assert np.allclose(x.sum(axis=0), margin_ak, rtol=1e-6)


def test_fit_without_pattern_reproduces_national_urban_rural_shares():
    counts = pd.DataFrame({"zone": ["A", "A", "B", "B"], "urban": [True, False, True, False],
                           "pop": [300.0, 100.0, 100.0, 500.0]})
    national = {"urban": {"at_least_basic": 90, "limited": 5, "unimproved": 4, "surface_water": 1},
                "rural": {"at_least_basic": 50, "limited": 20, "unimproved": 20, "surface_water": 10}}
    res = downscale.fit(counts, national, national_total=2000)
    out = res.served(["zone"]).set_index("zone")
    assert out["total"].sum() == pytest.approx(2000)
    # zone A: 600 urban + 200 rural persons after rescaling (x2)
    assert out.loc["A", "at_least_basic"] == pytest.approx(600 * 0.9 + 200 * 0.5)
    assert res.diagnostics["max_margin_err_pp"] < 1e-6


def test_fit_with_pattern_keeps_national_totals_and_moves_zones():
    counts = pd.DataFrame({"zone": ["A", "A", "B", "B"], "urban": [True, False, True, False],
                           "pop": [300.0, 100.0, 100.0, 500.0]})
    national = {"urban": {"good": 80, "bad": 20}, "rural": {"good": 40, "bad": 60}}
    pattern = pd.DataFrame({"good": [90, 30], "bad": [10, 70]}, index=["A", "B"])
    res = downscale.fit(counts, national, 1000, zone_survey=pattern, rungs=["good", "bad"])
    out = res.served(["zone"]).set_index("zone")
    base = downscale.fit(counts, national, 1000, rungs=["good", "bad"]).served(["zone"]).set_index("zone")
    assert out["good"].sum() == pytest.approx(base["good"].sum())        # national control total kept
    assert out.loc["A", "pct_good"] > base.loc["A", "pct_good"]          # zone A pushed towards its survey value


def test_system_estimates_priority_and_flags():
    df = pd.DataFrame({
        "system_id": ["net", "pt_rep", "pt_cat", "pt_dead", "pt_default"],
        "iso3": "AAA", "year": 2024,
        "system_kind": ["piped_network", "water_point", "water_point", "water_point", "water_point"],
        "technology": [None, "Hand Pump - Afridev", "Hand Pump", "Hand Pump", "Motorized Pump - Electric"],
        "functional": [True, True, True, False, np.nan],
        "reported_population": [np.nan, 5000, np.nan, np.nan, np.nan],
        "residential_connections": [1000, np.nan, np.nan, np.nan, np.nan],
        "public_taps": [10, np.nan, np.nan, np.nan, np.nan],
        "shared_catchment_population": [np.nan, 900, 120, 800, np.nan],
        "catchment_population": [np.nan, 1500, 200, 800, np.nan],
    })
    out = systems.estimate_population_served(df, household_size={"AAA": 4.0}).set_index("system_id")
    assert out.loc["net", "method"] == "connections"
    assert out.loc["net", "population_served"] == pytest.approx(1000 * 4 + 10 * 250)
    assert out.loc["pt_rep", "method"] == "reported" and "reported_exceeds_3x_capacity" in out.loc["pt_rep", "flags"]
    assert out.loc["pt_cat", "population_served"] == pytest.approx(120)    # below handpump capacity
    assert out.loc["pt_dead", "population_served"] == 0
    assert out.loc["pt_default", "method"] == "technology" and out.loc["pt_default", "population_served"] == 1000
    assert "functionality_unknown" in out.loc["pt_default", "flags"]
