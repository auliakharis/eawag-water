"""Spatial queries: population served by service-level rung inside any area, at 100 m resolution.

    from popserved import query
    m = query.load_model("KEN", 2024)
    query.served_within(m, lon=36.82, lat=-1.29, radius_km=5)      # circle around central Nairobi
    query.served_within(m, geometry=geojson_polygon)               # e.g. a utility service area

Uses the fitted downscaling model saved by downscale.save_model: pixel population (WorldPop, rescaled
to UN WPP) x share of its zone x urban/rural cell.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio import features
from rasterio.windows import from_bounds
from rasterio.windows import transform as window_transform

from . import paths, spatial


@dataclass
class Model:
    meta: dict
    shares: pd.DataFrame
    urban_blocks: np.ndarray
    zones: list

    @property
    def rungs(self) -> list[str]:
        return self.meta["rungs"]


def load_model(iso3: str, year: int, service: str = "water", root: Path | None = None) -> Model:
    d = Path(root or paths.PROCESSED / iso3.upper() / f"model_{service}_{year}")
    meta = json.loads((d / "meta.json").read_text())
    with rasterio.open(d / "urban_blocks.tif") as src:
        urban = src.read(1).astype(bool)
    return Model(meta, pd.read_csv(d / "shares.csv"), urban, spatial.read_geojson(Path(meta["zone_layer"])))


def circle(lon: float, lat: float, radius_km: float, n: int = 72) -> dict:
    """Geodesic-ish circle polygon (local equirectangular approximation, fine below ~100 km)."""
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    dlat = radius_km * 1000 / spatial.EARTH_M_PER_DEG
    dlon = dlat / max(np.cos(np.radians(lat)), 1e-6)
    ring = [(lon + dlon * np.cos(a), lat + dlat * np.sin(a)) for a in ang]
    return {"type": "Polygon", "coordinates": [ring + [ring[0]]]}


def _bounds(geom: dict) -> tuple[float, float, float, float]:
    coords = np.array([c for ring in (geom["coordinates"] if geom["type"] == "Polygon"
                                      else [r for p in geom["coordinates"] for r in p]) for c in ring])
    return coords[:, 0].min(), coords[:, 1].min(), coords[:, 0].max(), coords[:, 1].max()


def served_within(model: Model, geometry: dict | None = None, lon: float | None = None, lat: float | None = None,
                  radius_km: float | None = None) -> pd.DataFrame:
    """Population (persons) and share (%) by rung inside `geometry` or a circle; plus 'total'."""
    geom = geometry or circle(lon, lat, radius_km)
    f = model.meta["block_factor"]
    with rasterio.open(model.meta["population_raster"]) as src:
        win = from_bounds(*_bounds(geom), transform=src.transform).round_offsets().round_lengths()
        win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        pop = src.read(1, window=win, masked=True).filled(0).astype(float).clip(min=0) * model.meta["scale"]
        tr = window_transform(win, src.transform)
    inside = features.rasterize([(geom, 1)], out_shape=pop.shape, transform=tr, fill=0, dtype="uint8").astype(bool)
    zid = features.rasterize(((g, i + 1) for i, (_, g) in enumerate(model.zones)), out_shape=pop.shape,
                             transform=tr, fill=0, dtype="int32")
    rows = (np.arange(pop.shape[0]) + int(win.row_off)) // f
    cols = (np.arange(pop.shape[1]) + int(win.col_off)) // f
    urban = model.urban_blocks[np.clip(rows, 0, model.urban_blocks.shape[0] - 1)][:, np.clip(cols, 0, model.urban_blocks.shape[1] - 1)]
    names = np.array(["(outside zones)"] + [n for n, _ in model.zones], dtype=object)
    sh = model.shares.pivot_table(index=["zone", "urban"], columns="rung", values="pct")[model.rungs] / 100
    out = dict.fromkeys(model.rungs, 0.0)
    m = inside & (pop > 0)
    for z, u in {(int(a), bool(b)) for a, b in zip(zid[m], urban[m])}:
        cell = m & (zid == z) & (urban == u)
        key = (names[z], u)
        if key not in sh.index:
            continue
        p = pop[cell].sum()
        for r in model.rungs:
            out[r] += p * sh.loc[key, r]
    total = float(pop[inside].sum())
    res = pd.DataFrame({"rung": list(out), "population": list(out.values())})
    res["pct"] = 100 * res["population"] / total if total else np.nan
    return pd.concat([res, pd.DataFrame([{"rung": "total", "population": total, "pct": 100.0}])], ignore_index=True)
