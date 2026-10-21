"""The steps every source runs on its classified records, and combining the datasets of several sources.

A source pipeline builds one row per candidate with the identity and attribute columns, `included`, `reason`, `raw`
and a geometry in any CRS, then `finish`es it: location, duplicates and `kept`, validated against its table.
"""

import geopandas as gpd
import pandas as pd

from . import dedup
from .columns import Table
from .regions import assign


def _deduplicate(gdf: gpd.GeoDataFrame, table: type[Table], strategies: list[dedup.Strategy], priority):
    gdf = gdf.drop(columns=["duplicate_of", "dup_rule", "kept"], errors="ignore")
    gdf = gdf.join(dedup.find(gdf[gdf.included], strategies, priority=priority))
    gdf["kept"] = gdf.included & gdf.duplicate_of.isna()
    return table.conform(gdf)


def finish(
    gdf: gpd.GeoDataFrame,
    table: type[Table],
    regions: gpd.GeoDataFrame,
    strategies: list[dedup.Strategy],
    priority=dedup.default_priority,
) -> gpd.GeoDataFrame:
    """Representative point, country and region, duplicates among included records, `kept`; conformed to `table`."""
    gdf = gdf.to_crs(4326)
    point = gdf.geometry.representative_point()
    gdf = gdf.assign(lon=point.x, lat=point.y).drop(columns=["country", "region"], errors="ignore")
    return _deduplicate(gdf.join(assign(point, regions)), table, strategies, priority)


def combine(
    datasets: list[gpd.GeoDataFrame], table: type[Table], strategies: list[dedup.Strategy], sources: list[str]
) -> gpd.GeoDataFrame:
    """The shared columns (`table`) of finished datasets of several sources, deduplicated across sources: in a
    cluster the representative comes from the source listed first in `sources`, then by `dedup.default_priority`."""
    names = [c.name for c in table.columns()]
    gdf = gpd.GeoDataFrame(pd.concat([d[names] for d in datasets], ignore_index=True), crs=4326)
    return _deduplicate(gdf, table, strategies, dedup.source_rank(sources))
