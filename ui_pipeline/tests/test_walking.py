"""Numerical walking tests use synthetic rasters only; never require or fake MAP results."""

import json
import hashlib

import geopandas as gpd
import h3.api.basic_int as h3
import numpy as np
import pandas as pd
import pytest
import rasterio
from affine import Affine
from shapely.geometry import box

from ui_pipeline import aggregate, catalog, config, jmp, pipeline, population, raster
from ui_pipeline import walking as w
from ui_pipeline import walking_pipeline as wp
from ui_pipeline import walking_population as pop
from ui_pipeline.walking_report import comparison, write


def metric_lengths(height):
    return np.tile([np.hypot(dr, dc) for dr, dc in w.DIRECTIONS], (height, 1))


def test_constant_friction_multiple_sources_and_inclusive_threshold():
    f = np.ones((3, 7))
    out = w.accumulated_cost(f, np.array([[1, 0], [1, 6]]), metric_lengths(3), threshold=2)
    np.testing.assert_allclose(out[1], [0, 1, 2, np.inf, 2, 1, 0])
    assert out[0, 1] == pytest.approx(np.sqrt(2))
    assert np.isinf(out[0, 2])


def test_variable_friction_chooses_cheaper_detour():
    f = np.ones((3, 5))
    f[1, 1:4] = 100
    out = w.accumulated_cost(f, np.array([[1, 0]]), metric_lengths(3), threshold=10)
    assert out[1, 4] == pytest.approx(2 + 2 * np.sqrt(2))
    assert np.isinf(out[1, 2])


def test_mean_endpoint_edge_cost():
    out = w.accumulated_cost(np.array([[1., 3., 1.]]), np.array([[0, 0]]), metric_lengths(1), threshold=4)
    np.testing.assert_allclose(out, [[0, 2, 4]])


def test_barriers_no_corner_cutting_and_unreachable_sources():
    f = np.array([[1, np.inf, 1], [np.nan, 1, 1], [0, -1, 1.]])
    out = w.accumulated_cost(f, np.array([[0, 0], [0, 1], [-1, 0]]), metric_lengths(3))
    assert np.isfinite(out).sum() == 1
    assert np.isinf(w.accumulated_cost(f, np.empty((0, 2)), metric_lengths(3))).all()


def test_geodesic_distance_accounts_for_latitude():
    east = w.DIRECTIONS.index((0, 1))
    equator = w.edge_lengths(Affine(1 / 120, 0, 0, 0, -1 / 120, 1 / 240), 1)[0, east]
    north = w.edge_lengths(Affine(1 / 120, 0, 0, 0, -1 / 120, 60 + 1 / 240), 1)[0, east]
    assert equator == pytest.approx(927.66, abs=0.1)
    assert north / equator == pytest.approx(0.5, abs=0.002)


@pytest.mark.parametrize("size", [2, 4, 7])
def test_tiled_paths_equal_whole_grid_across_boundaries(size):
    rng = np.random.default_rng(7)
    f = rng.uniform(0.012, 0.04, (17, 23))
    f[2:8, 8] = np.inf
    seeds = np.array([[3, 9], [6, 2], [12, 19], [0, 0]])
    lengths = w.edge_lengths(Affine(1 / 120, 0, 5, 0, -1 / 120, 60), len(f))
    full = w.accumulated_cost(f, seeds, lengths)
    halo = w.halo_pixels(lengths)
    tiled = np.full(f.shape, np.inf)
    for core in w.windows(f.shape[1], f.shape[0], size):
        ext = w.expand(core, halo, f.shape[1], f.shape[0])
        er, ec, eh, ew = int(ext.row_off), int(ext.col_off), int(ext.height), int(ext.width)
        rr, cc, hh, ww = int(core.row_off), int(core.col_off), int(core.height), int(core.width)
        costs = w.accumulated_cost(f[er:er + eh, ec:ec + ew], seeds - [er, ec], lengths[er:er + eh])
        tiled[rr:rr + hh, cc:cc + ww] = costs[rr - er:rr - er + hh, cc - ec:cc - ec + ww]
    np.testing.assert_allclose(tiled, full, rtol=1e-12)


def test_source_eligibility_is_not_improvement_or_infrastructure():
    types = ["water_tap", "water_well", "spring", "fountain", "fountain", "spring_box", "storage_tank",
             "water_tower", "water_works", "water_point", "water_point", "drinking_water_point", "water_point"]
    df = pd.DataFrame({"feature_type": types, "layer": ["access_point"] * len(types), "kept": True,
                       "availability": "undetermined", "potable": "undetermined", "jmp_class": "unimproved"})
    df.loc[4, "potable"] = "yes"
    df.loc[5:8, "layer"] = "infrastructure"
    df.loc[9, "availability"] = "non_functional"
    df.loc[10, "potable"] = "no"
    df.loc[11, "kept"] = False
    df.loc[12, "availability"] = "conflicting"
    assert np.flatnonzero(w.eligible(df)).tolist() == [0, 1, 2, 4]


def geotiff(path, values, transform, nodata):
    with rasterio.open(path, "w", driver="GTiff", width=values.shape[1], height=values.shape[0], count=1,
                       dtype=values.dtype, crs=4326, transform=transform, nodata=nodata) as dst:
        dst.write(values, 1)
    return path


def provenance(path, transform):
    path.with_suffix(".json").write_text(json.dumps({"asset": w.ASSET, "band": "friction", "units": "min/m",
                                                    "transform": list(transform)[:6]}))


def test_input_validation_rejects_wrong_asset_units_grid_coverage_and_cost(tmp_path):
    t = Affine(1 / 120, 0, 0, 0, -1 / 120, 1)
    path = geotiff(tmp_path / "friction.tif", np.full((24, 24), 0.012, np.float32), t, -9999)
    provenance(path, t)
    info = w.inspect(path, [0.07, 0.87, 0.12, 0.92])
    assert 2 <= info["halo"] <= 3
    with pytest.raises(ValueError, match="extent"):
        w.inspect(path, [-1, -1, 1, 1])
    sidecar = json.loads(path.with_suffix(".json").read_text())
    sidecar["asset"] = "healthcare_accessibility"
    path.with_suffix(".json").write_text(json.dumps(sidecar))
    with pytest.raises(ValueError, match="walking_only"):
        w.inspect(path, [0.07, 0.87, 0.12, 0.92])
    with pytest.raises(ValueError, match="range"):
        w.validate_values(np.ma.array([0.002, 0.02]))
    w.validate_values(np.ma.array([0.012, -9999], mask=[False, True]))
    wrong_grid = Affine(1, 0, 1, 0, -1, 1)
    geotiff(path, np.full((24, 24), 0.012, np.float32), wrong_grid, -9999)
    provenance(path, wrong_grid)
    with pytest.raises(ValueError, match="30-arcsecond"):
        w.inspect(path, [0.07, 0.87, 0.12, 0.92])


def test_population_rollups_conserve_direct_raster_counts_and_h3_ancestry():
    lon, lat = np.array([0.001, 0.04, 0.07, 0.2]), np.array([0.001, 0.03, 0.08, 0.2])
    weights = np.array([2., 7., 11., 13.])
    stats = pop.pixel_table(lon, lat, np.array([0, 0, 1, 1]), weights, np.array([1, 0, 1, 255]))
    wp.validate_stats(stats)
    np.testing.assert_allclose(stats.sum(), [33, 13, 20, 13])
    for res in config.HEX:
        rolled = aggregate.rollup(stats, aggregate.parent(stats.index.get_level_values("cell"), res))
        np.testing.assert_allclose(rolled.sum(), stats.sum())
    regions = aggregate.rollup(stats, stats.index.get_level_values("region"))
    assert regions.loc[0, "pop_walk_total"] == 9
    assert regions.loc[1, "pop_walk_covered"] == 11
    # Ratio of sums, not mean of 2/9 and 11/24.
    assert stats.pop_walk_covered.sum() / stats.pop_walk_total.sum() == pytest.approx(13 / 33)
    expected = aggregate.parent([h3.latlng_to_cell(a, b, config.POP_RES) for a, b in zip(lat, lon)], max(config.HEX))
    assert set(stats.index.get_level_values("cell")) == set(expected)


def test_raster_pipeline_crosses_national_and_hex_boundaries(tmp_path, monkeypatch):
    t = Affine(1 / 120, 0, 0, 0, -1 / 120, 0.2)
    f = np.full((24, 24), 0.012, np.float32)
    f[9, 11] = -9999
    friction = geotiff(tmp_path / "friction.tif", f, t, -9999)
    provenance(friction, t)
    smod = np.full(f.shape, 11, np.uint8)
    smod[:, 15] = 10  # barrier prevents reaching a close source on the other side
    water = geotiff(tmp_path / "smod.tif", smod, t, 0)
    x, y = t.c + 10.5 * t.a, t.f + 8.5 * t.e
    sources = pd.DataFrame({"kept": [True], "layer": ["access_point"], "feature_type": ["water_tap"],
                            "availability": ["functional"], "potable": ["yes"], "jmp_class": ["improved"],
                            "lon": [x], "lat": [y]})
    sources.to_parquet(tmp_path / "water.parquet")
    # The source lies just west of the artificial national boundary.
    west, south, east, north = 0.05, 0.05, 0.15, 0.15
    boundary = 11 / 120
    regions = gpd.GeoDataFrame({"country": ["A", "B"], "iso": ["A-1", "B-1"]},
                              geometry=[box(west, south, boundary, north), box(boundary, south, east, north)], crs=4326)
    info = w.inspect(friction, regions.total_bounds)
    cache = tmp_path / "cache"
    cache.mkdir()
    coverage, audit = wp.route({"friction": friction, "smod": water, "water": tmp_path / "water.parquet"},
                               regions, cache, info, workers=1)
    assert audit["usable_source_pixels"] == 1
    # Simulate a restart with completed window caches: the numerical solver must not run again.
    def should_not_route(*args, **kwargs):
        raise AssertionError("completed routing tile recomputed")
    with monkeypatch.context() as cached:
        cached.setattr(w, "accumulated_cost", should_not_route)
        _, again = wp.route({"friction": friction, "smod": water, "water": tmp_path / "water.parquet"},
                            regions, cache, info, workers=1)
    assert again == audit
    with rasterio.open(coverage) as src:
        near_x, near_y = t.c + 11.5 * t.a, t.f + 8.5 * t.e
        source_hex, target_hex = aggregate.parent([h3.latlng_to_cell(y, x, 9), h3.latlng_to_cell(near_y, near_x, 9)], 6)
        assert source_hex != target_hex  # the same path crosses both H3 and national boundaries
        assert pop.sample(src, np.array([near_x]), np.array([near_y])).tolist() == [1]
        unknown_x, unknown_y = t.c + 11.5 * t.a, t.f + 9.5 * t.e
        assert pop.sample(src, np.array([unknown_x]), np.array([unknown_y])).tolist() == [255]
    # Fine HRSL pixels on both sides, with exact direct weights and one missing friction cell.
    ht = Affine(1 / 1200, 0, west, 0, -1 / 1200, north)
    hrsl = np.zeros((120, 120), np.float32)
    positions = [(x, y, 3.), (near_x, near_y, 7.), (unknown_x, unknown_y, 5.), (0.14, 0.06, 11.)]
    for px, py, weight in positions:
        rr, cc = rasterio.transform.rowcol(ht, px, py)
        hrsl[rr, cc] = weight
    hrsl_path = geotiff(tmp_path / "hrsl.tif", hrsl, ht, 0)
    monkeypatch.setattr(config, "WINDOW", 120)
    monkeypatch.setattr(population, "WINDOW", 120)
    stats = pop.run(hrsl_path, regions, coverage, cache / "population", workers=1)
    np.testing.assert_allclose(stats.sum(), [26, 10, 16, 5])
    national = aggregate.rollup(stats, regions.country.to_numpy()[stats.index.get_level_values("region")])
    assert national.loc["B", "pop_walk_covered"] == 7  # source in A serves population in B
    # Cached rerun gives identical results without recomputing HRSL windows.
    pd.testing.assert_frame_equal(stats, pop.run(hrsl_path, regions, coverage, cache / "population", workers=1))


def test_jmp_missing_limited_not_zero_and_comparison_plot(tmp_path):
    raw = pd.DataFrame({"iso3": ["KEN", "NAM"], "year": [2024, 2024], "pop_t": [100., 30.],
                        "wat_basal_t": [60., 80.], "wat_lim_t": [20., -999]})
    table = jmp.latest(raw)
    people = jmp.people(table, catalog.JMP_INDICATORS)
    assert people.loc["KE", "jmp_lim_pop"] == 100000
    assert people.loc["NA", "jmp_lim_pop"] == 0
    counts = pd.DataFrame({"pop_walk_total": [10., 0.], "pop_walk_covered": [7., 0.],
                           "pop_walk_uncovered": [3., 0.], "pop_walk_unknown": [1., 0.]}, index=["KE", "NA"])
    out = comparison(counts, table, {"KE": "Kenya", "NA": "Namibia"})
    assert out.loc["KE", "within_pct"] == 70
    assert out.loc["KE", "beyond_or_no_route_pct"] == 20
    assert np.isnan(out.loc["NA", "within_pct"]) and np.isnan(out.loc["NA", "jmp_lim_t"])
    write(counts, table, {"KE": "Kenya", "NA": "Namibia"}, tmp_path)
    assert all((tmp_path / f"walking-jmp.{ext}").stat().st_size > 100 for ext in ("svg", "png", "csv"))


def test_optional_catalog_and_browser_rounding():
    assert "walking" not in {l["id"] for l in catalog.layers()}
    assert "walking" in {l["id"] for l in catalog.layers(True)}
    assert "pop_walk_covered" not in catalog.hex_fields()
    assert "pop_hw_off_main" in catalog.hex_fields(True)
    counts = pd.DataFrame({"pop_walk_total": [10.4], "pop_walk_covered": [4.6], "pop_walk_uncovered": [5.8]}, index=["A"])
    record = pipeline.stats(counts, pd.DataFrame({"name": ["A"]}, index=["A"]))["A"]
    assert record["pop_walk_covered"] + record["pop_walk_uncovered"] == record["pop_walk_total"]


def test_walking_overlay_is_transparent_off_coverage(tmp_path):
    import io
    from PIL import Image

    t = Affine(1 / 120, 0, 0, 0, -1 / 120, 0.1)
    values = np.full((12, 12), 255, np.uint8)
    values[3:9, 3:9] = 0
    values[5:7, 5:7] = 1
    path = geotiff(tmp_path / "coverage.tif", values, t, 255)
    raster._grids.update(paths={"walk": str(path)}, zooms={"walk": (10, 10)}, kind="walking")
    try:
        png = raster.tile((10, 512, 511))
        image = np.array(Image.open(io.BytesIO(png)).convert("RGBA"))
        assert set(np.unique(image[:, :, 3])) == {0, 90}
        assert raster.tile((10, 514, 511)) is None
    finally:
        for value in raster._grids.values():
            if hasattr(value, "close"):
                value.close()
        raster._grids.clear()


def test_direct_download_is_checksum_identified_without_ee_sidecar(tmp_path, monkeypatch):
    from water_core.config import Data

    folder = tmp_path / "accessibility" / "map_fs2019"
    folder.mkdir(parents=True)
    t = Affine(1 / 120, 0, 0, 0, -1 / 120, 1)
    path = geotiff(folder / w.DOWNLOAD_FILENAME, np.full((24, 24), 0.012, np.float32), t, -9999)
    manifest = tmp_path / "test-manifest.json"
    record = {"asset": "Explorer:2020_walking_only_friction_surface", "band": "friction", "units": "min/m",
              "crs": "EPSG:4326", "transform": list(t)[:6], "bytes": path.stat().st_size,
              "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "nominal_year": 2019}
    manifest.write_text(json.dumps(record))
    monkeypatch.setattr(w, "DOWNLOAD_MANIFEST", manifest)
    assert w.input_path(Data(tmp_path)) == path
    info = w.inspect(path, [0.07, 0.87, 0.12, 0.92])
    assert info["provenance"]["asset"] != w.ASSET  # original download identity is preserved
    assert not path.with_suffix(".json").exists()
    with path.open("ab") as f:
        f.write(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        w.inspect(path, [0.07, 0.87, 0.12, 0.92])


def test_preflight_enforces_worker_and_slurm_memory_budget(tmp_path, monkeypatch):
    from water_core.config import Data, area

    regions = tmp_path / "regions.parquet"
    regions.touch()
    monkeypatch.setattr(config, "inputs", lambda *a: {"regions": regions})
    monkeypatch.setattr(config, "cache", lambda *a: tmp_path)
    monkeypatch.setattr(config, "out", lambda *a: tmp_path / "ui")
    monkeypatch.setattr(config, "WORKERS", 4)
    monkeypatch.setattr(pipeline, "read_regions", lambda *a: gpd.GeoDataFrame(geometry=[box(0, 0, 1, 1)], crs=4326))
    monkeypatch.setattr(w, "inspect", lambda *a: {"halo": 3, "core": [0, 0, 120, 120],
                                                "provenance": {"asset": "test"}})
    monkeypatch.setenv("SLURM_CPUS_PER_TASK", "4")
    monkeypatch.setenv("SLURM_MEM_PER_NODE", "24576")
    assert not wp.problems(Data(tmp_path), area("africa"))
    monkeypatch.setenv("SLURM_MEM_PER_NODE", "4096")
    assert any("SLURM memory" in p for p in wp.problems(Data(tmp_path), area("africa")))
    monkeypatch.setenv("SLURM_CPUS_PER_TASK", "2")
    assert any("exceeds SLURM_CPUS" in p for p in wp.problems(Data(tmp_path), area("africa")))


@pytest.mark.parametrize("value", [0, 255])
def test_walking_empty_tile_preserves_valid_zeros(tmp_path, value):
    # Regression: GDAL remaps valid zero to one if destination nodata is zero.
    path = geotiff(tmp_path / "empty.tif", np.full((120, 120), value, np.uint8),
                   Affine(1/120, 0, 0, 0, -1/120, 0), 255)
    raster._grids.update(paths={"walk": str(path)}, zooms={"walk": (10, 10)}, kind="walking")
    try:
        assert raster.tile((10, 512, 512)) is None
    finally:
        for v in raster._grids.values():
            if hasattr(v, "close"): v.close()
        raster._grids.clear()


def test_walking_display_clips_to_reporting_polygon(tmp_path):
    import io
    import shapely
    from PIL import Image
    from rasterio.warp import transform_bounds
    path = geotiff(tmp_path / "covered.tif", np.ones((120, 120), np.uint8),
                   Affine(1/120, 0, 0, 0, -1/120, 0), 255)
    clip = [box(*transform_bounds("EPSG:4326", "EPSG:3857", 0, -.35, .1, 0))]
    raster._grids.update(paths={"walk": str(path)}, zooms={"walk": (10, 10)}, kind="walking",
                         clip=clip, clip_tree=shapely.STRtree(clip))
    try:
        a = np.asarray(Image.open(io.BytesIO(raster.tile((10, 512, 512)))).convert("RGBA"))
        assert (a[10:240, :70, 3] == 90).all()
        assert (a[:, 75:, 3] == 0).all()
        assert raster.tile((10, 513, 512)) is None
    finally:
        for v in raster._grids.values():
            if hasattr(v, "close"): v.close()
        raster._grids.clear()


def test_exact_fifteen_minute_cutoff():
    # One step is exactly 15 min, a second step is strictly beyond the threshold.
    out = w.accumulated_cost(np.full((1, 3), 15.), np.array([[0, 0]]), metric_lengths(1))
    np.testing.assert_array_equal(out, [[0., 15., np.inf]])


def test_subpixel_island_keeps_transparent_parent_for_children(tmp_path):
    import io
    import shapely
    from PIL import Image
    from rasterio.warp import transform_bounds
    path = geotiff(tmp_path / "covered.tif", np.ones((120, 120), np.uint8),
                   Affine(1/120, 0, 0, 0, -1/120, 0), 255)
    clip = [box(*transform_bounds("EPSG:4326", "EPSG:3857", .0016, -.0018, .0018, -.0016))]
    raster._grids.update(paths={"walk": str(path)}, zooms={"walk": (10, 11)}, kind="walking",
                         clip=clip, clip_tree=shapely.STRtree(clip))
    try:
        parent = raster.tile((10, 512, 512))
        assert parent is not None  # writer must traverse its children
        assert not np.asarray(Image.open(io.BytesIO(parent)).convert("RGBA"))[:, :, 3].any()
        child = raster.tile((11, 1024, 1024))
        assert np.asarray(Image.open(io.BytesIO(child)).convert("RGBA"))[:, :, 3].any()
    finally:
        for v in raster._grids.values():
            if hasattr(v, "close"): v.close()
        raster._grids.clear()


@pytest.mark.parametrize("fraction", [0., .25, 1.])
def test_adjusted_hybrid_preserves_prem_and_restricts_only_off(fraction):
    from ui_pipeline import hybrid
    fields = {"pop_jmp": np.array([100., 100., 0.]), "pop_prem": np.array([70., 0., 0.]),
              "pop_h_off_main": np.array([20., 90., 0.])}
    before = {k: v.copy() for k, v in fields.items()}
    adjusted = hybrid.walking_adjusted(fields, np.full(3, fraction))
    np.testing.assert_allclose(fields["pop_prem"] + adjusted["pop_hw_off_main"],
                               [70 + 20*fraction, 90*fraction, 0])
    for key in fields:
        np.testing.assert_array_equal(fields[key], before[key])


def test_adjusted_hybrid_is_restricted_before_all_rollups():
    from ui_pipeline import hybrid
    rng = np.random.default_rng(12)
    n=120
    fields = {"pop_jmp": rng.uniform(1,100,n)}
    for suffix in ["", "_lo", "_hi"]:
        prem = fields["pop_jmp"] * rng.uniform(0,1,n)
        fields["pop_prem"+suffix] = prem
        for scenario in ["main", "lower", "upper"]:
            fields["pop_h_off_"+scenario+suffix] = (fields["pop_jmp"]-prem)*rng.uniform(0,1,n)
    fractions = rng.uniform(0,1,n); fractions[:2] = [0,1]
    t = pd.DataFrame({**fields, **hybrid.walking_adjusted(fields, fractions)})
    hybrid.validate_walking(t)
    # Each aggregation sums people first; every scenario and gradient must retain its bound.
    cells = np.array([h3.latlng_to_cell(float(y),float(x),9) for x,y in zip(rng.uniform(30,31,n),rng.uniform(-1,0,n))],dtype=np.uint64)
    for res in [4,5,6,9]:
        hybrid.validate_walking(t.groupby(aggregate.parent(cells,res)).sum())
    for labels in [np.arange(n)//10, np.arange(n)//40, np.zeros(n)]:
        hybrid.validate_walking(t.groupby(labels).sum())
    with pytest.raises(ValueError, match="fraction"):
        hybrid.walking_adjusted(fields, np.full(n,1.01))
    # Counterexample to applying a coarse/national walking percentage: service and walking differ by cell.
    base={"pop_jmp":np.array([100.,100.]), "pop_prem":np.array([50.,50.]), "pop_h_off_main":np.array([50.,0.])}
    out=hybrid.walking_adjusted(base,np.array([0.,1.]))
    assert (base["pop_prem"]+out["pop_hw_off_main"]).sum()==100  # coarse scaling incorrectly yields 125


def test_fine_walking_population_keeps_mixed_cell_fraction():
    weights=np.array([2.,6.]); lon=np.array([36.82001,36.82002]); lat=np.array([-1.29001,-1.29002])
    fine=pop.pixel_table(lon,lat,np.array([0,0]),weights,np.array([1,255]),res=9)
    assert len(fine)==1
    assert h3.get_resolution(int(fine.index[0][0]))==9
    assert fine.pop_walk_covered.iloc[0]/fine.pop_walk_total.iloc[0]==.25
