"""Admin regions shared by all sources: `Data.regions(area)`, columns iso, name, country, area_km2 (land), geometry.

osm_pipeline builds them (admin_level 4 regions tiling the countries); every dataset assigns its records with `assign`.
"""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from .config import Data


def read(area: str, data: Data | None = None) -> gpd.GeoDataFrame:
    path = (data or Data.from_env()).regions(area)
    if not path.exists():
        raise SystemExit(f"no regions at {path}: run `python -m osm_pipeline regions --area {area}` first")
    return gpd.read_parquet(path)


def assign(points: gpd.GeoSeries, regions: gpd.GeoDataFrame) -> pd.DataFrame:
    """`region` and `country` of each point (None outside); a point in several regions takes the first."""
    pts = points.to_crs(regions.crs).values
    polys = regions.geometry.values
    shapely.prepare(polys)
    r, p = shapely.STRtree(pts).query(polys, predicate="contains")
    order = np.lexsort((r, p))
    r, p = r[order], p[order]
    first = np.r_[True, p[1:] != p[:-1]] if len(p) else np.zeros(0, bool)
    region, country = np.full(len(pts), None, object), np.full(len(pts), None, object)
    region[p[first]], country[p[first]] = regions.iso.to_numpy()[r[first]], regions.country.to_numpy()[r[first]]
    return pd.DataFrame({"region": region, "country": country}, index=points.index)
