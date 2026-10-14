"""Download all public mWater water assets (pipes, taps, tanks, sources, ...) worldwide.

Records are paged by _id from the public mWater API (no login needed) and each page is
cached in data/raw/water_asset/, so an interrupted run resumes where it stopped.
Personal fields (creator/editor names, contact names and phone numbers) are dropped.
Countries come from the location, else from the mWater admin region, the linked water system
or the parent asset (see `country_source`).

Usage:
    python scripts/scrape_water_assets.py
    python scripts/scrape_water_assets.py --page-size 10000

Outputs:
    data/water_asset.gpkg                       all records, original geometry (points/lines/polygons)
    outputs/water_asset_by_type.csv             record count per asset type
    outputs/water_asset_by_country_type.csv     record count per country and asset type
"""
import argparse
import json
import time

import geopandas as gpd
import pandas as pd
import requests
from shapely.geometry import shape

from count_water_points import API, ROOT, load_borders

ENTITY = "water_asset"
RAW_DIR = ROOT / "data" / "raw" / ENTITY
IMAGE_URL = API + "/images/{}?h=640"
PERSONAL = {
    "_created_by", "_modified_by", "_roles",
    "primary_contact_name", "primary_contact_position", "primary_contact_phone",
    "secondary_contact_name", "secondary_contact_position", "secondary_contact_phone",
    "customer_id", "conn_meter_number", "connection_seal",
}
# household connections carry the customer's name and home address in these fields
PERSONAL_FOR_CONNECTIONS = {"name", "address", "description"}


def scrub(e):
    """Drop personal fields from one record."""
    drop = PERSONAL | (PERSONAL_FOR_CONNECTIONS if e.get("type") == "connection" else set())
    return {k: v for k, v in e.items() if k not in drop}


def fetch_pages(page_size):
    """Yield pages of records sorted by _id, using cached pages where available."""
    last_id, i = None, 0
    while True:
        cache = RAW_DIR / f"page_{i:05d}.json"
        if cache.exists():
            rows = json.loads(cache.read_text())
            clean = [scrub(e) for e in rows]
            if clean != rows:  # cache written by an older version with a shorter PERSONAL list
                rows = clean
                cache.write_text(json.dumps(rows))
        else:
            params = {"sort": json.dumps(["_id"]), "limit": page_size}
            if last_id:
                params["filter"] = json.dumps({"_id": {"$gt": last_id}})
            r = requests.get(f"{API}/entities/{ENTITY}", params=params, timeout=900)
            r.raise_for_status()
            rows = [scrub(e) for e in r.json()]
            RAW_DIR.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(rows))
            time.sleep(1)  # be polite to the API
        print(f"page {i}: {len(rows)} records", flush=True)
        if not rows:
            return
        yield rows
        if len(rows) < page_size:
            return
        last_id, i = rows[-1]["_id"], i + 1


def to_geom(loc):
    """GeoJSON dict -> shapely geometry; None if missing or malformed (e.g. one-point lines)."""
    if not isinstance(loc, dict) or not loc.get("coordinates"):
        return None
    try:
        return shape(loc)
    except Exception:
        return None


def to_frame(rows):
    """Records -> GeoDataFrame; nested values (photos, lists) are stored as JSON strings."""
    df = pd.DataFrame(rows)
    df["raw_location"] = df["location"].map(lambda v: json.dumps(v) if isinstance(v, dict) else None)
    geom = [to_geom(loc) for loc in df.pop("location")]
    df["location_valid"] = [g is not None for g in geom]
    photos = df.get("photos", pd.Series(index=df.index, dtype=object))
    df["n_photos"] = [len(p) if isinstance(p, list) else 0 for p in photos]
    df["photo_url"] = [IMAGE_URL.format(p[0]["id"]) if isinstance(p, list) and p else None for p in photos]
    for col in df.columns:
        if df[col].map(lambda v: isinstance(v, (list, dict))).any():
            df[col] = df[col].map(lambda v: json.dumps(v) if isinstance(v, (list, dict)) else v)
    return gpd.GeoDataFrame(df, geometry=geom, crs="EPSG:4326")


def fetch_by_ids(endpoint, ids, fields, cache_name, batch=500):
    """Look up records by _id in batches; results are cached as {_id: record}."""
    cache = ROOT / "data" / "raw" / cache_name
    known = json.loads(cache.read_text()) if cache.exists() else {}
    todo = sorted({str(i) for i in ids} - set(known))
    for k in range(0, len(todo), batch):
        chunk = todo[k:k + batch]
        query = [int(i) for i in chunk] if endpoint == "admin_regions" else chunk
        r = requests.get(f"{API}/{endpoint}", timeout=300, params={
            "filter": json.dumps({"_id": {"$in": query}}), "fields": json.dumps(fields)})
        r.raise_for_status()
        found = {str(e["_id"]): e for e in r.json()}
        known.update({i: found.get(i) for i in chunk})  # None = not found / private
        time.sleep(1)  # be polite to the API
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(known))
    return known


def region_iso3(region_ids):
    """mWater admin_region id -> ISO3 code of its country."""
    ids = pd.Series(region_ids).dropna().astype(int).unique()
    regions = fetch_by_ids("admin_regions", ids, {"_id": 1, "iso3": 1}, "admin_regions.json")
    return {int(k): v["iso3"] for k, v in regions.items() if v and v.get("iso3")}


def add_country(gdf, world):
    """Attach iso3/country, trying in order: location inside a Natural Earth border, the record's
    mWater admin_region, its water system's admin_region, its parent asset's country.
    `country_source` says which one was used."""
    pts = gpd.GeoDataFrame(geometry=gdf.geometry.representative_point(), crs=gdf.crs)
    hit = gpd.sjoin(pts, world, how="left", predicate="within")
    hit = hit[~hit.index.duplicated()]
    gdf["iso3"] = hit["iso3"]
    gdf["country_source"] = gdf["iso3"].notna().map({True: "location", False: None})

    iso_of = region_iso3(gdf["admin_region"])
    by_region = gdf["admin_region"].map(lambda r: iso_of.get(int(r)) if pd.notna(r) else None)
    fill = gdf["iso3"].isna() & by_region.notna()
    gdf.loc[fill, ["iso3", "country_source"]] = list(zip(by_region[fill], ["admin_region"] * fill.sum()))

    missing = gdf["iso3"].isna() & gdf["water_system"].notna()
    systems = fetch_by_ids("entities/water_system", gdf.loc[missing, "water_system"].unique(),
                           {"_id": 1, "admin_region": 1}, "water_system_regions.json")
    sys_region = {k: v.get("admin_region") for k, v in systems.items() if v}
    iso_of.update(region_iso3(list(sys_region.values())))
    by_system = gdf["water_system"].map(lambda s: iso_of.get(int(sys_region[s])) if sys_region.get(s) else None)
    fill = gdf["iso3"].isna() & by_system.notna()
    gdf.loc[fill, ["iso3", "country_source"]] = list(zip(by_system[fill], ["water_system"] * fill.sum()))

    by_parent = gdf["parent"].map(gdf.set_index("_id")["iso3"]) if "parent" in gdf else None
    if by_parent is not None:
        fill = gdf["iso3"].isna() & by_parent.notna()
        gdf.loc[fill, ["iso3", "country_source"]] = list(zip(by_parent[fill], ["parent"] * fill.sum()))

    # last resort: most common country among other assets of the same (private) water system
    known = gdf.dropna(subset=["iso3", "water_system"]).groupby("water_system")["iso3"] \
        .agg(lambda s: s.value_counts().index[0])
    by_siblings = gdf["water_system"].map(known)
    fill = gdf["iso3"].isna() & by_siblings.notna()
    gdf.loc[fill, ["iso3", "country_source"]] = list(zip(by_siblings[fill], ["water_system_assets"] * fill.sum()))

    gdf["country"] = gdf["iso3"].map(world.set_index("iso3")["name"]).fillna(gdf["iso3"])
    agree = gdf["country_source"].eq("location") & by_region.notna()
    print(f"location vs admin_region country agree for {(gdf.loc[agree, 'iso3'] == by_region[agree]).mean():.1%} "
          f"of {agree.sum():,} records")
    print(gdf["country_source"].value_counts(dropna=False).to_string())
    return gdf


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--page-size", type=int, default=20_000)
    args = p.parse_args()

    rows = [e for page in fetch_pages(args.page_size) for e in page]
    gdf = add_country(to_frame(rows), load_borders())

    gpkg = ROOT / "data" / f"{ENTITY}.gpkg"
    gdf.to_file(gpkg, layer=ENTITY, driver="GPKG", geometry_type="Unknown")

    out = ROOT / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    gdf["type"].value_counts(dropna=False).rename_axis("type").reset_index(name="count") \
        .to_csv(out / f"{ENTITY}_by_type.csv", index=False)
    gdf.groupby(["iso3", "country", "type"], dropna=False).size().reset_index(name="count") \
        .sort_values("count", ascending=False).to_csv(out / f"{ENTITY}_by_country_type.csv", index=False)

    print(f"\n{len(gdf):,} records ({gdf.geometry.notna().sum():,} with location, "
          f"{(gdf.n_photos > 0).sum():,} with photos) in {gdf.iso3.nunique()} countries -> {gpkg}")


if __name__ == "__main__":
    main()
