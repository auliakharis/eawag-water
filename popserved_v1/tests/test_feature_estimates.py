import numpy as np
import pandas as pd
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin  # noqa: E402

from popserved import feature_estimates as fe  # noqa: E402
from popserved import spatial  # noqa: E402

RES = 0.00083333333


def test_source_class_and_capacity_labels():
    ft = pd.Series(["water_tap", "water_well", "water_well", "spring", "drinking_water_point"])
    js = pd.Series(["undetermined", "borehole", "unprotected_well", "surface_water", "protected_spring"])
    cls, harm = fe.source_class(ft, js)
    assert cls.tolist() == ["piped_public", "non_piped_improved", "unimproved", "surface_water", "non_piped_improved"]
    tech = fe.technology_label(ft, harm)
    assert tech.tolist() == ["public tap", "hand pump", "open well", "spring", "public tap"]


@pytest.fixture()
def grid(tmp_path):
    arr = np.full((60, 60), 10, dtype="float32")  # 36,000 people, uniform
    path = tmp_path / "pop.tif"
    with rasterio.open(path, "w", driver="GTiff", height=60, width=60, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(30.0, 0.0, RES, RES), nodata=-1) as dst:
        dst.write(arr, 1)
    return spatial.PopulationGrid(path)


def test_estimate_dependent_share_capacity_and_kinds(grid, monkeypatch):
    nat = {a: {"improved": 80.0, "unimproved": 15.0, "surface_water": 5.0, "piped": 60.0,
               "f_off": 0.5, "f_npip": 0.25, "fallback": ""} for a in ("urban", "rural")}
    monkeypatch.setattr(fe, "national_context", lambda iso3: nat)
    c = (30.0 + 30 * RES, -30 * RES)
    f = pd.DataFrame({
        "feature_id": ["tap", "tap_dup", "well", "tower", "lake", "private"],
        "lon": [c[0]] * 6, "lat": [c[1]] * 6,
        "layer": ["access_point", "access_point", "access_point", "infrastructure", "infrastructure", "access_point"],
        "feature_type": ["water_tap", "water_tap", "water_well", "water_tower", "reservoir", "water_tap"],
        "kept": [True, False, True, True, True, False], "included": [True, True, True, True, True, False],
        "availability": ["functional", "functional", "non_functional", "undetermined", "undetermined", "functional"],
        "jmp_source": ["public_tap", "public_tap", "borehole", "not_applicable", "not_applicable", "public_tap"],
        "reason": [None] * 5 + ["access=private"], "duplicate_of": [None, "tap", None, None, None, None]})
    blocks, btr = grid.block_sums(10)
    out = fe.estimate(f, grid, 1.0, np.zeros(blocks.shape, bool), btr, "AAA", 2024).set_index("feature_id")
    assert out["estimate_kind"].tolist() == ["access_point", "duplicate", "access_point", "network_asset",
                                              "water_body", "excluded"]
    # the only active access point is the tap (well non-functional, duplicate and excluded rows inactive):
    # dependent share 80 % x 0.5 = 40 % of the 1 km catchment, capped at 250 users per tap
    assert out.loc["tap", "dependent_share"] == pytest.approx(0.4)
    assert out.loc["tap", "population_served"] == pytest.approx(min(0.4 * out.loc["tap", "pop_within_1km"], 250))
    assert out.loc["well", "population_served"] == 0 and out.loc["well", "method"] == "non_functional"
    assert out.loc["tower", "method"] == "network_proxy_2km_piped" and out.loc["tower", "population_served"] > 0
    assert np.isnan(out.loc["lake", "population_served"]) and np.isnan(out.loc["tap_dup", "population_served"])
    assert out.loc["private", "note"] == "excluded in input: access=private"


def test_describe_says_what_decided_each_estimate(grid, monkeypatch):
    nat = {a: {"improved": 80.0, "unimproved": 15.0, "surface_water": 5.0, "piped": 60.0,
               "f_off": 0.5, "f_npip": 0.25, "fallback": ""} for a in ("urban", "rural")}
    monkeypatch.setattr(fe, "national_context", lambda iso3: nat)
    c = (30.0 + 30 * RES, -30 * RES)
    f = pd.DataFrame({"feature_id": ["tap", "well", "lake"], "lon": [c[0]] * 3, "lat": [c[1]] * 3,
                      "layer": ["access_point", "access_point", "infrastructure"],
                      "feature_type": ["water_tap", "water_well", "reservoir"], "kept": True, "included": True,
                      "availability": ["functional", "non_functional", "undetermined"],
                      "jmp_source": ["public_tap", "borehole", "not_applicable"], "reason": None, "duplicate_of": None})
    blocks, btr = grid.block_sums(10)
    est = fe.estimate(f, grid, 1.0, np.zeros(blocks.shape, bool), btr, "AAA", 2024)
    d = fe.describe(est, {"AAA": "WorldPop; JMP"}).set_index(est["feature_id"])
    assert d.loc["tap", "limited_by"] == "capacity_cap"          # 40 % of ~31,000 people > 250
    assert d.loc["tap", "explanation"].startswith("250 users: capped at the design capacity")
    assert d.loc["well", "limited_by"] == "non_functional"
    assert d.loc["lake", "limited_by"] == "not_estimated_water_body"
    assert (d["algorithm"] == fe.ALGORITHM).all() and (d["inputs"] == "WorldPop; JMP").all()
