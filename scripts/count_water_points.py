"""Count public mWater entities (default: water points) per country and visualize them.

For each country, entities inside the country's bounding box are fetched from the
public mWater API (no login needed), then clipped to the real Natural Earth border.

Usage:
    python scripts/count_water_points.py                      # default country list
    python scripts/count_water_points.py --countries UGA HTI  # ISO3 codes
    python scripts/count_water_points.py --entity water_system

Outputs in --out (default: outputs/):
    counts_<entity>.csv, counts_<entity>.png, map_<entity>.png
Raw API responses are cached in data/raw/ so re-runs do not hit the API again.
"""
import argparse
import json
import time
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd
import requests
from matplotlib.colors import LogNorm

API = "https://api.mwater.co/v3"
BORDERS_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
               "master/geojson/ne_50m_admin_0_countries.geojson")
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"

DEFAULT_COUNTRIES = [
    "UGA", "KEN", "TZA", "ETH", "RWA", "BDI", "MWI", "ZMB", "MOZ", "MDG",
    "COD", "NGA", "GHA", "LBR", "SLE", "MLI", "BFA", "NER", "SEN", "CMR",
    "HTI", "HND", "GTM", "BOL", "PER", "NPL", "BGD", "IND", "KHM", "PHL",
]


def load_borders():
    path = ROOT / "data" / "ne_50m_admin_0_countries.geojson"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print("Downloading Natural Earth country borders...")
        r = requests.get(BORDERS_URL, timeout=120)
        r.raise_for_status()
        path.write_bytes(r.content)
    world = gpd.read_file(path)
    # ADM0_A3 is always set, unlike ISO_A3 (-99 for e.g. France, Norway)
    return world[["ADM0_A3", "NAME", "geometry"]].rename(columns={"ADM0_A3": "iso3", "NAME": "name"})


def fetch_bbox(entity, iso3, bounds):
    """Fetch public entities inside a bounding box, cached per entity/country."""
    cache = RAW_DIR / f"{entity}_{iso3}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    x0, y0, x1, y1 = bounds
    poly = {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
    params = {
        "filter": json.dumps({"location": {"$geoIntersects": {"$geometry": poly}}}),
        "fields": json.dumps({"_id": 1, "location": 1, "type": 1}),
        "limit": 2_000_000,
    }
    r = requests.get(f"{API}/entities/{entity}", params=params, timeout=900)
    r.raise_for_status()
    rows = r.json()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(rows))
    time.sleep(1)  # be polite to the API
    return rows


def to_points(rows):
    """Turn API rows into a point GeoDataFrame (polygons are reduced to their first vertex)."""
    records = []
    for e in rows:
        loc = e.get("location") or {}
        c = loc.get("coordinates")
        if not c:
            continue
        while isinstance(c[0], list):
            c = c[0]
        records.append({"_id": e["_id"], "type": e.get("type"), "lon": c[0], "lat": c[1]})
    df = pd.DataFrame(records, columns=["_id", "type", "lon", "lat"])
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs="EPSG:4326")


def collect(entity, countries, world):
    counts, points = [], []
    for iso3 in countries:
        country = world[world.iso3 == iso3]
        if country.empty:
            print(f"{iso3}: not found in Natural Earth, skipping")
            continue
        name = country.name.iloc[0]
        try:
            rows = fetch_bbox(entity, iso3, country.total_bounds)
        except Exception as e:
            print(f"{iso3} {name}: API error {e}")
            continue
        pts = to_points(rows)
        inside = pts[pts.within(country.geometry.iloc[0])].copy()
        inside["iso3"] = iso3
        points.append(inside)
        counts.append({
            "iso3": iso3, "country": name, "in_bbox": len(pts), "count": len(inside),
            "share_with_type": round(inside["type"].notna().mean(), 3) if len(inside) else None,
            "top_type": inside["type"].mode().iloc[0] if inside["type"].notna().any() else None,
        })
        print(f"{iso3} {name:28s} {len(inside):>8d} (bbox {len(pts)})", flush=True)
    counts = pd.DataFrame(counts).sort_values("count", ascending=False)
    points = pd.concat(points, ignore_index=True) if points else to_points([])
    return counts, points


def plot_bar(counts, entity, path):
    fig, ax = plt.subplots(figsize=(8, max(4, 0.3 * len(counts))))
    c = counts.sort_values("count")
    ax.barh(c["country"], c["count"], color="#2a7ab0")
    for y, v in enumerate(c["count"]):
        ax.text(v, y, f" {v:,}", va="center", fontsize=8)
    ax.set_xlabel(f"public mWater {entity} records")
    ax.set_title(f"Public mWater {entity} per country")
    ax.spines[["top", "right"]].set_visible(False)
    ax.margins(x=0.15)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_map(counts, points, world, entity, path):
    sel = world.merge(counts[["iso3", "count"]], on="iso3")
    fig, ax = plt.subplots(figsize=(14, 7))
    world.plot(ax=ax, color="#eeeeee", edgecolor="white", linewidth=0.3)
    # log scale: one country (Uganda) would otherwise wash out all the others
    norm = LogNorm(vmin=max(1, sel["count"].min()), vmax=max(2, sel["count"].max()))
    sel.plot(ax=ax, column="count", cmap="Blues", norm=norm, edgecolor="#555555", linewidth=0.4,
             legend=True, legend_kwds={"label": f"{entity} count (log scale)", "shrink": 0.5})
    if len(points):
        ax.scatter(points.lon, points.lat, s=0.05, color="#d1495b", alpha=0.3, linewidths=0)
    x0, y0, x1, y1 = sel.total_bounds
    ax.set_xlim(x0 - 5, x1 + 5)
    ax.set_ylim(y0 - 5, y1 + 5)
    ax.set_axis_off()
    ax.set_title(f"Public mWater {entity}: country totals (shading) and individual records (red dots)")
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--countries", nargs="+", default=DEFAULT_COUNTRIES, help="ISO3 codes")
    p.add_argument("--entity", default="water_point", help="mWater entity type code")
    p.add_argument("--out", type=Path, default=ROOT / "outputs")
    args = p.parse_args()

    world = load_borders()
    counts, points = collect(args.entity, args.countries, world)
    args.out.mkdir(parents=True, exist_ok=True)
    counts.to_csv(args.out / f"counts_{args.entity}.csv", index=False)
    plot_bar(counts, args.entity, args.out / f"counts_{args.entity}.png")
    plot_map(counts, points, world, args.entity, args.out / f"map_{args.entity}.png")
    print(f"\nTotal inside borders: {counts['count'].sum():,}. Outputs in {args.out}")


if __name__ == "__main__":
    main()
