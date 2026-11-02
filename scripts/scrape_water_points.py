"""Download all public mWater water points worldwide (taps, handpumps, kiosks, wells, ...).

Water point = "location where people gather or access water for drinking, domestic use,
or agriculture". Pages of records are cached in data/raw/water_point_all/ so re-runs are fast.

Usage:
    python scripts/scrape_water_points.py

Output:
    data/water_point.gpkg
"""
import json
import time

import geopandas as gpd
import pandas as pd
import requests

from count_water_points import API, ROOT, load_borders

URL = f"{API}/entities/water_point"
RAW_DIR = ROOT / "data" / "raw" / "water_point_all"
PAGE_SIZE = 50_000
DROP = {"_created_by", "_modified_by", "_roles"}  # user ids / names of the people who edited the record


def download():
    """Page through all records sorted by _id; each page is cached as JSON."""
    rows, last_id, i = [], None, 0
    while True:
        cache = RAW_DIR / f"page_{i:05d}.json"
        if cache.exists():
            page = json.loads(cache.read_text())
        else:
            params = {"sort": json.dumps(["_id"]), "limit": PAGE_SIZE}
            if last_id:
                params["filter"] = json.dumps({"_id": {"$gt": last_id}})
            r = requests.get(URL, params=params, timeout=900)
            r.raise_for_status()
            page = [{k: v for k, v in e.items() if k not in DROP} for e in r.json()]
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(page))
            time.sleep(1)  # be polite to the API
        rows += page
        print(f"page {i}: {len(page):,} records (total {len(rows):,})", flush=True)
        if len(page) < PAGE_SIZE:
            return rows
        last_id, i = page[-1]["_id"], i + 1


def to_geodataframe(rows):
    df = pd.DataFrame(rows)
    loc = df.pop("location")
    lon = loc.map(lambda l: l["coordinates"][0] if isinstance(l, dict) and l.get("type") == "Point" else None)
    lat = loc.map(lambda l: l["coordinates"][1] if isinstance(l, dict) and l.get("type") == "Point" else None)
    df["photo_url"] = df.get("photos", pd.Series(dtype=object)).map(
        lambda p: f"{API}/images/{p[0]['id']}?h=640" if isinstance(p, list) and p else None)
    for col in df.columns:  # lists/dicts (photos, metadata) -> JSON text so they fit in a GeoPackage
        if df[col].map(lambda v: isinstance(v, (list, dict))).any():
            df[col] = df[col].map(lambda v: json.dumps(v) if isinstance(v, (list, dict)) else v)
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(lon, lat), crs="EPSG:4326")


def add_country(gdf):
    world = load_borders()
    hit = gpd.sjoin(gdf[["geometry"]], world, how="left", predicate="within")
    hit = hit[~hit.index.duplicated()]
    gdf["iso3"], gdf["country"] = hit["iso3"], hit["name"]
    return gdf


def main():
    gdf = add_country(to_geodataframe(download()))
    out = ROOT / "data" / "water_point.gpkg"
    gdf.to_file(out, layer="water_point", driver="GPKG")
    print(f"\n{len(gdf):,} water points saved to {out}")
    print("\nTop types:\n" + gdf["type"].value_counts().head(10).to_string())
    print("\nTop countries:\n" + gdf["country"].value_counts(dropna=False).head(10).to_string())


if __name__ == "__main__":
    main()
