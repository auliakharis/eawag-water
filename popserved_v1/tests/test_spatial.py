import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin  # noqa: E402

from popserved import spatial  # noqa: E402

RES = 0.00083333333


@pytest.fixture()
def grid(tmp_path):
    """40 x 40 cells near the equator: left half 10 people/cell, right half 1, one nodata cell."""
    arr = np.ones((40, 40), dtype="float32")
    arr[:, :20] = 10
    arr[0, 0] = -99999
    path = tmp_path / "pop.tif"
    with rasterio.open(path, "w", driver="GTiff", height=40, width=40, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(30.0, 0.0, RES, RES), nodata=-99999) as dst:
        dst.write(arr, 1)
    return spatial.PopulationGrid(path, strip_rows=15)


def test_total_and_block_sums(grid):
    total = 40 * 20 * 10 + 40 * 20 - 10
    assert grid.total() == pytest.approx(total)
    blocks, _ = grid.block_sums(10)
    assert blocks.shape == (4, 4) and blocks.sum() == pytest.approx(total)


def test_zone_counts_and_urban_classification(grid):
    blocks, btr = grid.block_sums(10)
    urban, _ = spatial.classify_urban_blocks(blocks, btr, urban_share=0.5)
    assert not urban[:, 2:].any() and urban.sum() == 5          # densest blocks first, ~50 % of people
    urban, _ = spatial.classify_urban_blocks(blocks, btr, urban_share=7990 / 8790)
    assert urban[:, :2].all() and not urban[:, 2:].any()        # the dense half holds 7990 people
    left = {"type": "Polygon", "coordinates": [[(30.0, 0.0), (30.0 + 20 * RES, 0.0), (30.0 + 20 * RES, -40 * RES),
                                                (30.0, -40 * RES), (30.0, 0.0)]]}
    counts = grid.zone_counts({"zone": [("left", left)]}, urban_blocks=urban)
    by = counts.groupby(["zone", "urban"], dropna=False)["pop"].sum()
    assert by[("left", True)] == pytest.approx(40 * 20 * 10 - 10)
    assert counts["pop"].sum() == pytest.approx(grid.total())


def test_point_catchments_share_overlaps(grid):
    lon = np.array([30.0 + 30 * RES, 30.0 + 30 * RES])
    lat = np.array([-20 * RES, -20 * RES])
    c = grid.point_catchments(lon, lat, radius_m=300, active=np.array([True, True]))
    assert c.local_pop[0] == pytest.approx(c.local_pop[1]) and c.local_pop[0] > 0
    assert c.shared_pop.sum() == pytest.approx(c.local_pop[0])   # co-located points split the people
    assert (c.n_neighbours == 1).all()
