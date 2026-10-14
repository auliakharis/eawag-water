"""Download all public records of one or more mWater entity types worldwide.

Default entities:
    water_service_provider        utility / committee that operates water points or systems
    water_system                  scheme supplying water through a distribution network (has pop_served)
    wastewater_treatment_system   system that treats wastewater or sewage

Country = the Natural Earth country containing the location, else the country of the record's
mWater admin_region (`country_source` says which).

Usage:
    python scripts/scrape_entities.py
    python scripts/scrape_entities.py water_system

Output:
    data/<entity>.gpkg for each entity
"""
import argparse
import json
import time

import geopandas as gpd
import pandas as pd
import requests
from shapely.geometry import shape

from count_water_points import API, ROOT, load_borders
from scrape_water_assets import region_iso3

DEFAULT = ["water_service_provider", "water_system", "wastewater_treatment_system"]
DROP = {"_created_by", "_modified_by", "_roles"}  # user ids / names of the people who edited the record


def download(entity, page_size=50_000):
    """Page through all records sorted by _id; each page is cached as JSON."""
    raw = ROOT / "data" / "raw" / entity
    rows, last_id, i = [], None, 0
    while True:
        cache = raw / f"page_{i:05d}.json"
        if cache.exists():
            page = json.loads(cache.read_text())
        else:
            params = {"sort": json.dumps(["_id"]), "limit": page_size}
            if last_id:
                params["filter"] = json.dumps({"_id": {"$gt": last_id}})
            r = requests.get(f"{API}/entities/{entity}", params=params, timeout=900)
            r.raise_for_status()
            page = [{k: v for k, v in e.items() if k not in DROP} for e in r.json()]
            raw.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(page))
            time.sleep(1)  # be polite to the API
        rows += page
        print(f"  page {i}: {len(page):,} records", flush=True)
        if len(page) < page_size:
            return rows
        last_id, i = page[-1]["_id"], i + 1


def to_geom(loc):
    try:
        return shape(loc) if isinstance(loc, dict) and loc.get("coordinates") else None
    except Exception:
        return None  # malformed geometry


def to_geodataframe(rows):
    df = pd.DataFrame(rows)
    geom = df.pop("location").map(to_geom) if "location" in df else None
    if "photos" in df:
        df["photo_url"] = df["photos"].map(
            lambda p: f"{API}/images/{p[0]['id']}?h=640" if isinstance(p, list) and p else None)
    for col in df.columns:  # lists/dicts (photos, shape, metadata) -> JSON text so they fit in a GeoPackage
        if df[col].map(lambda v: isinstance(v, (list, dict))).any():
            df[col] = df[col].map(lambda v: json.dumps(v) if isinstance(v, (list, dict)) else v)
    return gpd.GeoDataFrame(df, geometry=geom, crs="EPSG:4326")


def add_country(gdf, world):
    pts = gpd.GeoDataFrame(geometry=gdf.geometry.representative_point(), crs=gdf.crs)
    hit = gpd.sjoin(pts, world, how="left", predicate="within")
    hit = hit[~hit.index.duplicated()]
    gdf["iso3"] = hit["iso3"]
    gdf["country_source"] = gdf["iso3"].notna().map({True: "location", False: None})
    if "admin_region" in gdf:
        iso_of = region_iso3(gdf["admin_region"])
        by_region = gdf["admin_region"].map(lambda r: iso_of.get(int(r)) if pd.notna(r) else None)
        fill = gdf["iso3"].isna() & by_region.notna()
        gdf.loc[fill, "iso3"] = by_region[fill]
        gdf.loc[fill, "country_source"] = "admin_region"
    gdf["country"] = gdf["iso3"].map(world.set_index("iso3")["name"]).fillna(gdf["iso3"])
    return gdf


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("entities", nargs="*", default=DEFAULT, help="mWater entity codes")
    args = p.parse_args()

    world = load_borders()
    for entity in args.entities:
        print(f"\n== {entity}")
        gdf = add_country(to_geodataframe(download(entity)), world)
        out = ROOT / "data" / f"{entity}.gpkg"
        gdf.to_file(out, layer=entity, driver="GPKG", geometry_type="Unknown")
        print(f"{len(gdf):,} records -> {out}")
        print(f"  without location: {gdf.geometry.isna().sum():,}, without country: {gdf['iso3'].isna().sum():,}")
        print("  top countries: " + ", ".join(f"{c} ({n:,})" for c, n in gdf["country"].value_counts().head(5).items()))


if __name__ == "__main__":
    main()
