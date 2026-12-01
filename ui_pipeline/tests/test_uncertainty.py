"""Uncertainty layer (Monte Carlo draws of the hybrid, completeness from source overlap), on synthetic data."""

import numpy as np
import pandas as pd
import pytest

from ui_pipeline import access, catalog, downscale, hybrid, uncertainty
from ui_pipeline.config import TYPES, UNC_DRAWS
from water_core.dedup import M_PER_DEG


def test_chapman_estimate_and_variance():
    n, var = uncertainty.chapman(100, 100, 50)
    assert n == pytest.approx(101 * 101 / 51 - 1)
    assert var == pytest.approx(101 * 101 * 50 * 50 / (51**2 * 52))
    assert uncertainty.chapman(100, 100, 100)[1] == 0  # every point seen by both: nothing missing, no variance


def ap(country, seen):
    return pd.DataFrame({"layer": "access_point", "country": country, "seen": seen})


def test_completeness_uses_the_most_overlapping_pair_else_pools():
    # KE: mwater 60 (40 also in wpdx), wpdx 50, osm 10 alone; TZ: 3 shared points only
    ke = ap("KE", ["mwater;wpdx"] * 40 + ["mwater"] * 20 + ["wpdx"] * 10 + ["osm"] * 10)
    tz = ap("TZ", ["mwater;wpdx"] * 3 + ["mwater"] * 30)
    infra = pd.DataFrame({"layer": ["infrastructure"], "country": ["KE"], "seen": ["osm"]})
    c = uncertainty.completeness(pd.concat([ke, tz, infra], ignore_index=True))
    assert c.loc["KE", ["a", "b", "m", "n_a", "n_b", "seen", "mapped"]].tolist() == [
        "mwater",
        "wpdx",
        40,
        60,
        50,
        70,
        80,
    ]
    n, _ = uncertainty.chapman(60, 50, 40)
    assert c.loc["KE", "missing"] == pytest.approx(n - 70) and c.loc["KE", "method"] == "chapman"
    assert c.loc["TZ", "method"] == "pooled" and np.isnan(c.loc["TZ", "missing"])
    capped = uncertainty.completeness(ap("UG", ["a;b"] * 7 + ["a"] * 500 + ["b"] * 500), max_missing=2)
    assert capped.loc["UG", "missing"] == 2 * 1007 and capped.loc["UG", "raw"] > 2 * 1007


def test_capped_countries_draw_near_their_cap_not_zero():
    # raw estimate far above the cap with a wide sd (little overlap): the draws sit at the cap, never near 0
    comp = pd.DataFrame({"mapped": [1000], "raw": [30_000.0], "missing": [3000.0], "sd": [8_000.0],
                         "method": ["chapman"]}, index=["NG"])  # fmt: skip
    rng = np.random.default_rng(2)
    d = np.array([uncertainty.draw_missing(comp, rng).NG for _ in range(2000)])
    assert (d == 3000).mean() > 0.99


def test_draw_missing_keeps_the_mean_and_pools_ratios():
    comp = pd.DataFrame({"mapped": [100, 50], "raw": [20.0, np.nan], "missing": [20.0, np.nan], "sd": [5.0, np.nan],
                         "method": ["chapman", "pooled"]}, index=["KE", "TZ"])  # fmt: skip
    rng = np.random.default_rng(0)
    d = pd.DataFrame([uncertainty.draw_missing(comp, rng) for _ in range(4000)])
    assert d.KE.mean() == pytest.approx(20, abs=0.3) and (d >= 0).all().all()
    assert d.TZ.mean() == pytest.approx(10, abs=0.1)  # 50 x KE's ratio 0.2
    alone = uncertainty.draw_missing(comp.loc[["TZ"]], rng)
    assert alone.TZ == 0  # no country to pool from


def test_rate_draws_centre_on_the_hybrid_rate_and_move_by_group():
    value = pd.Series(["y"] * 30 + ["n"] * 10 + ["y"] * 2 + ["n"] * 2 + ["?"] * 4)
    group = pd.Series(["A"] * 40 + ["B"] * 8)
    rng = np.random.default_rng(1)
    draws = np.array([uncertainty.rate_draw(value, {"y": 1.0, "n": 0.0}, [group], rng, k=10) for _ in range(3000)])
    mean = hybrid.rate(value, {"y": 1.0, "n": 0.0}, [group], k=10)
    assert draws[:, -1].mean() == pytest.approx(mean[-1], abs=0.01)
    assert (draws[:, :40] == draws[:, [0]]).all() and (draws[:, 40:] == draws[:, [40]]).all()  # one value per group
    assert draws[:, -1].std() > draws[:, 0].std()  # B states 4, A 40: B's rate is less certain


def test_rows_are_the_stats_tables_keys():
    cells = np.array([0x89283082803FFFF, 0x89283082807FFFF, 0x89283082803FFFF], np.uint64)
    codes, idx = uncertainty.rows(cells, np.array([0, 0, 1]), 6)
    assert idx.names == ["cell", "region"] and len(idx) == 2 and codes.tolist() == [0, 0, 1]


def test_quantiles_per_unit():
    t = pd.DataFrame({f: [float(k), 2.0 * k] for k, f in enumerate(uncertainty.DRAWS)} | {"pop": [1.0, 2.0]})
    q = uncertainty.quantiles(t)
    n = len(uncertainty.DRAWS) - 1
    assert q.pop_mc_q50.tolist() == pytest.approx([n / 2, n]) and q.pop_mc_q05[0] == pytest.approx(0.05 * n)
    assert set(uncertainty.quantiles(t, drop=True).columns) == {"pop", *uncertainty.QUANT}


def scene(n_mapped: int = 4, overlap: int = 2):
    """Two countries along the equator: 40 populated cells, 100 m apart, in KE, 10 in TZ (no JMP); taps among them."""
    lon = np.r_[np.arange(40) * 100, 20_000 + np.arange(10) * 100] / M_PER_DEG
    lat = np.zeros(len(lon))
    country = np.array(["KE"] * 40 + ["TZ"] * 10)
    pop = np.full(len(lon), 200.0)
    z = np.log10(np.r_[np.linspace(10, 5000, 40), np.full(10, 50.0)])
    table = pd.DataFrame({"imp_prem_t": [30.0], "prop_u": [30.0]}, index=["KE"])
    rest = n_mapped - overlap
    seen = ["mwater;wpdx"] * overlap + ["mwater"] * (rest - rest // 2) + ["wpdx"] * (rest // 2)
    recs = pd.DataFrame({"layer": "access_point", "country": ["KE"] * n_mapped + ["TZ"], "seen": [*seen, "osm"],
                         "availability": "undetermined", "jmp_class": "undetermined", "feature_type": "water_tap",
                         "code": TYPES.index("tap"), "lon": np.r_[np.arange(n_mapped) * 1000, 20_500] / M_PER_DEG,
                         "lat": 0.0})  # fmt: skip
    recs.loc[0, ["availability", "jmp_class"]] = ["functional", "improved"]
    recs.loc[1, ["availability", "jmp_class"]] = ["non_functional", "unimproved"]
    pop_jmp = np.where(country == "KE", pop, 0.0)
    fit = downscale.Fit(1.0, 0.5, 1.5, 0.1, 0.2)
    rows = np.arange(len(lon)) // 5  # 10 stats rows of 5 cells
    cells, pts = access.xyz(lon, lat), access.xyz(recs.lon, recs.lat)
    return dict(cells=cells, pts=pts, records=recs, pop=pop, country=country, z=z, pop_jmp=pop_jmp, table=table,
                fit=fit, rows=rows, n_rows=10)  # fmt: skip


def test_run_draws_at_least_basic_within_bounds():
    s = scene()
    f, info = uncertainty.run(**s, seed=3)
    d = np.array([f[k] for k in uncertainty.DRAWS])
    assert d.shape == (UNC_DRAWS, 10)
    assert (d[:, 8:] == 0).all()  # TZ has no JMP estimate: no at least basic
    ke = d[:, :8].sum(1)
    assert (ke >= 0.3 * 8000 - 1e-6).all() and (ke <= 8000 + 1e-6).all()  # on premises 30 % at least, all at most
    assert ke.std() > 0  # the draws differ
    assert info["completeness"]["KE"]["method"] == "pooled"  # 2 shared points < UNC_MIN_OVERLAP
    assert info["completeness"]["TZ"]["pair"] is None and len(info["per_draw"]) == UNC_DRAWS
    assert np.array_equal(d, np.array([uncertainty.run(**s, seed=3)[0][k] for k in uncertainty.DRAWS]))  # seeded


def test_run_adds_missing_points_where_sources_overlap_little():
    full = scene(n_mapped=20, overlap=20)  # both sources saw every point: nothing missing
    part = scene(n_mapped=20, overlap=8)  # 8 of 20 shared: Chapman adds points
    f_full, _ = uncertainty.run(**full, seed=4)
    f_part, info = uncertainty.run(**part, seed=4)
    assert info["completeness"]["KE"]["method"] == "chapman" and info["completeness"]["KE"]["missing"] > 0
    assert f_full[uncertainty.MISSING].sum() == 0 and f_part[uncertainty.MISSING].sum() > 0
    ratio = info["completeness"]["KE"]["missing"] / 20
    assert info["completeness"]["TZ"]["method"] == "pooled"  # one source: KE's missing ratio for its one point
    assert 0 < f_part[uncertainty.MISSING][8:].sum() < f_part[uncertainty.MISSING][:8].sum()
    assert f_part[uncertainty.MISSING][8:].sum() == pytest.approx(ratio, abs=0.5)


def test_catalogue_uncertainty_layer_reads_its_fields():
    layer = next(x for x in catalog.LAYERS if x["id"] == "uncertainty")
    assert layer["compare"] in {m["id"] for m in layer["metrics"]}
    for m in layer["metrics"]:
        if "draws" in m:
            assert m["draws"]["fields"] == uncertainty.DRAWS and ("q" in m["draws"]) != ("width" in m["draws"])
    assert set(uncertainty.QUANT) | {uncertainty.MISSING} <= catalog.hex_fields()
    assert not set(uncertainty.DRAWS) & catalog.hex_fields()  # the tiles carry quantiles, not draws
