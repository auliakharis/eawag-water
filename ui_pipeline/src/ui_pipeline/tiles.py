"""Vector tiles (tippecanoe): kept records as points, the stats table as hexagons, admin regions."""

import json
import subprocess
from collections.abc import Iterable
from pathlib import Path

import geopandas as gpd
import h3.api.basic_int as h3
import pandas as pd

from water_core.utils import atomic

POINT_FIELDS = ["feature_id", "source", "feature_type", "availability", "jmp_class", "potable", "name", "observed",
                "capacity", "members", "photo_check", "photo_refined"]  # fmt: skip


def tippecanoe(path: Path, inputs: list[str], *args: str) -> None:
    with atomic(path) as tmp:
        cmd = ["tippecanoe", "-o", str(tmp), "--force", "--quiet", *args, *inputs]
        subprocess.run(cmd, check=True)


def write_seq(path: Path, features: Iterable[dict]) -> Path:
    with open(path, "w") as f:
        for feat in features:
            f.write(json.dumps(feat, separators=(",", ":"), ensure_ascii=False) + "\n")
    return path


def points(df: pd.DataFrame, path: Path, tmp: Path) -> None:
    """water.pmtiles, layer points: every record from z8 to z12 (overzoom beyond; the densest dropped where a tile
    is too large)."""
    props = df[POINT_FIELDS].astype(object).where(df[POINT_FIELDS].notna(), None).to_dict("records")
    feats = ({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]},
              "properties": {k: v for k, v in p.items() if v not in (None, "")}}
             for x, y, p in zip(df.lon, df.lat, props, strict=True))  # fmt: skip
    seq = write_seq(tmp / "points.geojsonl", feats)
    tippecanoe(path, [str(seq)], "-l", "points", "-Z8", "-z12", "-r1", "--drop-densest-as-needed", "-P")


def hexagons(levels: dict[int, tuple[pd.DataFrame, tuple[int, int]]], path: Path, tmp: Path) -> None:
    """hex.pmtiles, layer hex: per H3 resolution its rows (index: cell) in its zoom range; values rounded (zeros
    omitted), and the cell's area_km2."""

    def feats():
        for res, (t, (lo, hi)) in levels.items():
            for cell, row in zip(t.index, t.round().astype("int64").to_dict("records"), strict=True):
                ring = [[round(lng, 5), round(lat, 5)] for lat, lng in h3.cell_to_boundary(int(cell))]
                yield {"type": "Feature", "tippecanoe": {"minzoom": lo, "maxzoom": hi},
                       "geometry": {"type": "Polygon", "coordinates": [[*ring, ring[0]]]},
                       "properties": {"res": res, "area_km2": round(h3.cell_area(int(cell), "km^2"), 2),
                                      **{k: v for k, v in row.items() if v}}}  # fmt: skip

    seq = write_seq(tmp / "hex.geojsonl", feats())
    hi = max(z for _, (_, (_, z)) in levels.items())
    tippecanoe(path, [str(seq)], "-l", "hex", "-Z0", f"-z{hi}", "--no-feature-limit", "--no-tile-size-limit",
               "--no-tiny-polygon-reduction", "--no-simplification-of-shared-nodes", "-P")  # fmt: skip


def regions(adm1: gpd.GeoDataFrame, countries: gpd.GeoDataFrame, path: Path, tmp: Path) -> None:
    """regions.pmtiles, layers countries (iso, name) and adm1 (iso, name, country)."""
    files = []
    for name, gdf in (("countries", countries), ("adm1", adm1)):
        f = tmp / f"{name}.geojsonl"
        gdf[["iso", "name", "country", "geometry"]].to_file(f, driver="GeoJSONSeq", COORDINATE_PRECISION=6)
        files.append(f"-L{name}:{f}")
    tippecanoe(path, [], "-Z0", "-z10", "--detect-shared-borders", "--coalesce-densest-as-needed", *files)
