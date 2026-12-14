"""The steps every source runs on its classified records (combining sources: `merge_pipeline`).

A source pipeline builds one row per candidate with the identity and attribute columns, `included`, `reason`, `raw`
and a geometry in any CRS, then `finish`es it: location, duplicates and `kept`, validated against its table.
"""

import geopandas as gpd

from . import dedup
from .columns import Table
from .regions import assign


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
    gdf = gdf.assign(lon=point.x, lat=point.y).drop(columns=["country", "region", "duplicate_of", "dup_rule", "kept"],
                                                     errors="ignore")  # fmt: skip
    gdf = gdf.join(assign(point, regions))
    gdf = gdf.join(dedup.find(gdf[gdf.included], strategies, priority=priority))
    gdf["kept"] = gdf.included & gdf.duplicate_of.isna()
    return table.conform(gdf)
