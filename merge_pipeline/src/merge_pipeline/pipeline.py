"""Every source's dataset of the area -> `match.combine` -> photo checks (`photos.apply`) -> merged GeoParquet,
candidate pairs, report."""

import logging
from pathlib import Path

import geopandas as gpd

from water_core.config import Area, Data
from water_core.drinking_water import NAME
from water_core.schema import DrinkingWater
from water_core.utils import atomic, timed

from . import config, match, photos, report
from .schema import Merged

log = logging.getLogger(__name__)


def read(path: Path, source: str, area: Area) -> gpd.GeoDataFrame:
    """The shared columns of a source's dataset, conformed; a world dataset is read for the area's countries."""
    countries = area.countries if path.parent.name != area.name else None
    filters = [("country", "in", sorted(countries))] if countries else None
    gdf = gpd.read_parquet(path, columns=[c.name for c in DrinkingWater.columns()], filters=filters)
    try:
        gdf = DrinkingWater.conform(gdf)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None
    if other := sorted(set(gdf.source) - {source}):
        raise ValueError(f"{path}: records of other sources {other}")
    return gdf


def run(data: Data, area: Area) -> Path:
    inputs = config.inputs(data, area)
    with timed("read"):
        datasets = [read(path, source, area) for source, path in inputs.items()]
    for (source, path), d in zip(inputs.items(), datasets, strict=True):
        log.info("%s: %d rows, %d kept (%s)", source, len(d), d.kept.sum(), path)
    with timed("match"):
        merged, candidates = match.combine(datasets, config.SOURCES, config.NEAR_M, config.CANDIDATE_M)
    assert len(merged) == sum(map(len, datasets))
    if (csv := config.photos(data)).is_file():
        with timed("photos"):
            merged = photos.apply(merged, photos.read(csv), config.PHOTO_MIN_CONF)
    else:
        log.warning("no photo checks (%s): photo columns empty", csv)
        merged = photos.apply(merged, photos.read_empty(), config.PHOTO_MIN_CONF)
    merged = Merged.conform(merged)
    path = data.features(config.SOURCE, area.name, NAME)
    for frame, p in ((merged, path), (candidates, path.with_name("candidates.parquet"))):
        with atomic(p) as tmp:
            frame.to_parquet(tmp)
    k = report.write(merged, candidates, config.CANDIDATE_M, data.outputs(config.SOURCE, area.name, NAME))
    log.info("kept before, after, cross-source duplicates by source:\n%s", k.xs("ALL", level="country").to_string())
    log.info("%d rows, %d kept -> %s; %d candidate pairs", len(merged), merged.kept.sum(), path, len(candidates))
    return path
