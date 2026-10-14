"""Extract drinking-water infrastructure from an OpenStreetMap .osm.pbf extract (e.g. Geofabrik).

Nodes become points, open ways (pipelines) become lines, closed ways and multipolygon
relations become polygons. Each feature gets a `category` from the tag rules below;
all original OSM tags are kept in `tags` (JSON).

Usage:
    python scripts/extract_osm_water.py data/uganda-261013.osm.pbf
    python scripts/extract_osm_water.py data/*.osm.pbf --out data/osm_water.gpkg

Outputs:
    data/osm_water_<name>.gpkg (default), plus a category count printed to the console.
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import osmium
import pandas as pd
from shapely import wkb

ROOT = Path(__file__).resolve().parent.parent

# (key, value, extra condition on the other tags or None) -> category
RULES = [
    ("man_made", "water_tower", None, "water_tower"),
    ("man_made", "water_works", None, "treatment_plant"),
    ("man_made", "reservoir_covered", None, "storage_tank"),
    ("man_made", "storage_tank", lambda t: t.get("content") == "water", "storage_tank"),
    ("man_made", "water_well", None, "well"),
    ("man_made", "water_tap", None, "tap"),
    ("man_made", "pumping_station", lambda t: t.get("substance", "water") == "water", "pumping_station"),
    ("man_made", "pipeline", lambda t: t.get("substance") == "water", "pipeline"),
    ("amenity", "drinking_water", None, "drinking_water_point"),
    ("amenity", "water_point", None, "drinking_water_point"),
    ("natural", "spring", None, "spring"),
    ("water", "reservoir", None, "reservoir"),
    ("landuse", "reservoir", None, "reservoir"),
]
KEYS = sorted({k for k, *_ in RULES})
COLUMNS = ["name", "operator", "content", "substance", "drinking_water", "pump", "access",
           "capacity", "height", "location", "disused", "start_date"]


def categorize(tags):
    for key, value, cond, cat in RULES:
        if tags.get(key) == value and (cond is None or cond(tags)):
            return cat
    return None


def extract(path):
    geom = osmium.geom.WKBFactory()
    rows = []
    fp = (osmium.FileProcessor(str(path))
          .with_locations()
          .with_areas()
          .with_filter(osmium.filter.KeyFilter(*KEYS)))
    for obj in fp:
        tags = dict(obj.tags)
        cat = categorize(tags)
        if cat is None:
            continue
        try:
            if obj.is_node():
                g, osm_type, osm_id = geom.create_point(obj), "node", obj.id
            elif obj.is_area():
                g = geom.create_multipolygon(obj)
                osm_type = "way" if obj.from_way() else "relation"
                osm_id = obj.orig_id()
            elif obj.is_way():
                if obj.is_closed() and cat != "pipeline":
                    continue  # handled as an area
                g, osm_type, osm_id = geom.create_linestring(obj), "way", obj.id
            else:
                continue
        except Exception:
            continue  # broken geometry (missing nodes at the extract border, invalid rings)
        rows.append({"osm_type": osm_type, "osm_id": osm_id, "category": cat,
                     **{c: tags.get(c) for c in COLUMNS},
                     "tags": json.dumps(tags, ensure_ascii=False), "geometry": wkb.loads(g, hex=True)})
    df = pd.DataFrame(rows, columns=["osm_type", "osm_id", "category", *COLUMNS, "tags", "geometry"])
    return gpd.GeoDataFrame(df, geometry="geometry", crs="EPSG:4326")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pbf", nargs="+", type=Path)
    p.add_argument("--out", type=Path, help="output GeoPackage (default: data/osm_water_<first file>.gpkg)")
    args = p.parse_args()

    parts = []
    for path in args.pbf:
        print(f"Reading {path} ...", flush=True)
        gdf = extract(path)
        gdf["source_file"] = path.name
        parts.append(gdf)
    gdf = pd.concat(parts, ignore_index=True).drop_duplicates(["osm_type", "osm_id"])

    out = args.out or ROOT / "data" / f"osm_water_{args.pbf[0].name.split('.')[0]}.gpkg"
    gdf.to_file(out, layer="osm_water", driver="GPKG", geometry_type="Unknown")
    print(pd.crosstab(gdf["category"], gdf.geometry.geom_type, margins=True))
    print(f"\n{len(gdf):,} features -> {out}")


if __name__ == "__main__":
    main()
