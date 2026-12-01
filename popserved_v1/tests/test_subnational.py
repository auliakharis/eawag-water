import numpy as np
import pandas as pd
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin  # noqa: E402
from shapely.geometry import box  # noqa: E402

from popserved import subnational  # noqa: E402

RES = 0.00833333333  # ~1 km


def world_row(**over):
    row = {"iso3": "AAA", "year": 2024, "pop_t": 1000.0, "prop_u": 40.0,
           "wat_basal_u": 90.0, "wat_lim_u": 5.0, "wat_unimp_u": 4.0, "wat_ns_u": 1.0, "wat_sm_u": 60.0,
           "wat_basal_r": 50.0, "wat_lim_r": 20.0, "wat_unimp_r": 20.0, "wat_ns_r": 10.0, "wat_sm_r": 20.0,
           "san_basal_u": 80.0, "san_lim_u": 10.0, "san_unimp_u": 10.0, "san_ns_u": np.nan,
           "san_basal_r": 30.0, "san_lim_r": 10.0, "san_unimp_r": 40.0, "san_ns_r": 20.0,
           "san_basal_t": 50.0, "san_lim_t": 10.0, "san_unimp_t": 28.0, "san_ns_t": 12.0}
    row.update(over)
    return pd.Series(row)


def test_national_ladder_sm_ratio_and_blank_lowest_rung():
    nat, sm, fb = subnational.national_ladder(world_row(), "water")
    assert nat["urban"]["at_least_basic"] == 90 and sm["urban"] == pytest.approx(60 / 90) and fb == []
    nat, sm, fb = subnational.national_ladder(world_row(), "sanitation")
    assert nat["urban"]["open_defecation"] == 0 and sm is None  # blank lowest rung = 0; no SM estimate


def test_national_ladder_falls_back_to_total_and_gives_up_without_any():
    nat, _, fb = subnational.national_ladder(world_row(san_basal_r=np.nan), "sanitation")
    assert fb == ["rural"] and nat["rural"]["at_least_basic"] == 50
    assert subnational.national_ladder(world_row(), "hygiene")[0] is None


def test_split_safely_managed_keeps_ladder_at_100():
    shares = pd.DataFrame({"zone": ["z"] * 4, "urban": [True] * 2 + [False] * 2,
                           "rung": ["at_least_basic", "limited"] * 2, "pct": [90.0, 10.0, 50.0, 50.0]})
    out = subnational.split_safely_managed(shares, {"urban": 2 / 3, "rural": 0.4})
    flags = subnational.rung_flags("water", True)
    rungs = out[out["rung"].map(flags).fillna(False).astype(bool)].groupby("urban")["pct"].sum()
    assert rungs.tolist() == pytest.approx([100.0, 100.0])
    sm = out[(out.rung == "safely_managed") & out.urban]["pct"].iloc[0]
    assert sm == pytest.approx(60.0)


@pytest.fixture()
def raster(tmp_path):
    """20 x 20 cells: a dense west half and a sparse east half."""
    arr = np.ones((20, 20), dtype="float32")
    arr[:, :10] = 50
    path = tmp_path / "pop.tif"
    with rasterio.open(path, "w", driver="GTiff", height=20, width=20, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(30.0, 0.0, RES, RES), nodata=-1) as dst:
        dst.write(arr, 1)
    return path


def test_run_country_matches_national_totals(raster):
    world = pd.DataFrame([world_row()])
    west, east = box(30.0, -20 * RES, 30.0 + 10 * RES, 0), box(30.0 + 10 * RES, -20 * RES, 30.0 + 20 * RES, 0)
    res = subnational.run_country("AAA", 2024, world, raster, 1, {"adm1": [("W", west), ("E", east)]})
    rows = res["rows"]
    tot = rows[(rows.area == "total") & (rows.service == "water")].groupby("indicator")["population"].sum()
    # urban cells are whole ~1 km cells, so the urban share is ~40 % (not exact): totals within 1 %
    assert tot["safely_managed"] == pytest.approx(1e6 * (0.4 * 0.6 + 0.6 * 0.2), rel=0.01)
    assert tot["surface_water"] == pytest.approx(1e6 * (0.4 * 0.01 + 0.6 * 0.10), rel=0.01)
    # the dense (urban) west gets better water than the sparse (rural) east
    w = rows[(rows.area == "total") & (rows.service == "water") & (rows.indicator == "at_least_basic")]
    w = w.set_index("unit_id")["pct"]
    assert w["W"] > w["E"]
    ladder = rows[rows.is_rung].groupby(["unit_id", "area", "service"])["pct"].sum()
    assert np.allclose(ladder, 100)
