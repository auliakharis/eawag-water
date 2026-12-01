"""Sub-national population served for any country: every JMP service, ADM1 and ADM2, one year.

Generalises scripts/kenya_case_study.py to the global run (scripts/global_subnational.py):

  * WorldPop (100 m, or the 1 km UN-adjusted raster for quick runs), rescaled to the JMP/UN WPP total
  * urban/rural from density-ranked ~1 km blocks matching the JMP urban share (spatial.classify_urban_blocks)
  * JMP national urban/rural ladders as control totals (downscale.fit, IPF)
  * the regional pattern of the latest DHS survey where one exists (ingest.dhs.survey_pattern), using the
    survey's own region polygons; elsewhere urban/rural only
  * geoBoundaries gbOpen ADM1/ADM2 as reporting units

The fit runs on the basic-level ladder (the level DHS reports). Safely managed is then split off
at-least-basic with the national urban/rural ratio safely managed / at least basic, so sub-national
safely-managed differences come only from urban/rural composition and the at-least-basic pattern.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import downscale, spatial

# rungs the model is fitted on, with their JMP world-file stems; the last one may be blank in JMP (= 0)
FIT = {
    "water": {"at_least_basic": "wat_basal", "limited": "wat_lim", "unimproved": "wat_unimp", "surface_water": "wat_ns"},
    "sanitation": {"at_least_basic": "san_basal", "limited": "san_lim", "unimproved": "san_unimp",
                   "open_defecation": "san_ns"},
    "hygiene": {"basic": "hyg_bas", "limited": "hyg_lim", "no_facility": "hyg_ns"},
}
SM = {"water": "wat_sm", "sanitation": "san_sm"}
AREAS = (("urban", "u", True), ("rural", "r", False))


def _get(row: pd.Series, col: str) -> float:
    v = row.get(col)
    return float(v) if v is not None and pd.notna(v) else np.nan


def national_ladder(row: pd.Series, service: str) -> tuple[dict | None, dict | None, list[str]]:
    """JMP urban/rural shares (%) on the fitted rungs, the safely managed fraction of at least basic by
    area (None if not estimated), and the areas that fell back to the national total.

    An area without its own estimate takes the national total; JMP leaves an area blank mainly where it
    holds (almost) no one, e.g. rural Singapore.
    """
    stems = FIT[service]
    lowest = list(stems)[-1]

    def ladder(a):
        v = {r: _get(row, f"{s}_{a}") for r, s in stems.items()}
        if np.isnan(v[lowest]) and not any(np.isnan(x) for k, x in v.items() if k != lowest):
            v[lowest] = 0.0
        return None if any(np.isnan(x) for x in v.values()) else v

    out, sm, fallback = {}, {}, []
    for area, a, _ in AREAS:
        v = ladder(a)
        if v is None:
            v, a = ladder("t"), "t"
            fallback.append(area)
        if v is None:
            return None, None, fallback
        out[area] = v
        if service in SM:
            basal, s = _get(row, f"{FIT[service]['at_least_basic']}_{a}"), _get(row, f"{SM[service]}_{a}")
            sm[area] = min(max(s / basal, 0.0), 1.0) if basal > 0 and not np.isnan(s) else np.nan
    sm = sm if sm and not any(np.isnan(x) for x in sm.values()) else None
    return out, sm, fallback


def split_safely_managed(shares: pd.DataFrame, sm: dict) -> pd.DataFrame:
    """Add safely_managed and basic rows (zone x urban) from at_least_basic and the national ratio."""
    ab = shares[shares["rung"] == "at_least_basic"]
    f = ab["urban"].map({True: sm["urban"], False: sm["rural"]})
    return pd.concat([shares, ab.assign(rung="safely_managed", pct=ab["pct"] * f),
                      ab.assign(rung="basic", pct=ab["pct"] * (1 - f))], ignore_index=True)


def rung_flags(service: str, has_sm: bool) -> dict[str, bool]:
    """indicator -> is_rung. Rungs of one unit/area/service always sum to 100 %, so with safely managed
    at_least_basic is a derived total (not a rung), and without it at_least_basic is the top rung."""
    flags = {r: True for r in FIT[service]}
    if has_sm:
        flags.update({"safely_managed": True, "basic": True, "at_least_basic": False})
    return flags


def long_table(res: downscale.DownscaleResult, shares: pd.DataFrame, level: str, flags: dict) -> pd.DataFrame:
    """unit_id, area, indicator, is_rung, pct, area_population, population for one reporting level."""
    c = res.counts[res.counts[level].notna()]
    pop = c.groupby([level, "urban"])["pop"].sum()
    served = (c.merge(shares, on=["zone", "urban"]).assign(population=lambda d: d["pop"] * d["pct"] / 100)
              .groupby([level, "urban", "rung"])["population"].sum())
    frames = []
    for area, sel in (("urban", [True]), ("rural", [False]), ("total", [True, False])):
        p = pop[pop.index.get_level_values("urban").isin(sel)].groupby(level).sum()
        s = served[served.index.get_level_values("urban").isin(sel)].groupby([level, "rung"]).sum().unstack("rung")
        s = s.reindex(index=p.index, columns=list(flags)).fillna(0.0)
        long = s.stack().rename("population").reset_index()
        long["area_population"] = long[level].map(p)
        frames.append(long.assign(area=area))
    out = pd.concat(frames, ignore_index=True).rename(columns={level: "unit_id", "rung": "indicator"})
    out = out[out["area_population"] > 0]
    out["pct"] = 100 * out["population"] / out["area_population"]
    out["is_rung"] = out["indicator"].map(flags)
    return out[["unit_id", "area", "indicator", "is_rung", "pct", "area_population", "population"]]


def strip_rows_for(path: Path, factor: int, max_pixels: int = 20_000_000) -> int:
    import rasterio

    with rasterio.open(path) as src:
        width = src.width
    return max(factor, min(1000, max_pixels // width) // factor * factor)


def run_country(iso3: str, year: int, world: pd.DataFrame, raster: Path, factor: int,
                adm: dict[str, list[tuple[str, object]]], pattern: dict | None = None,
                model_dir: Path | None = None, nearest_within_deg: float = 0.05) -> dict:
    """Downscale every service for one country-year.

    raster : WorldPop raster for `year` (100 m with factor 10, or 1 km with factor 1: urban/rural is
             always classified on ~1 km blocks)
    adm    : {"adm1": [(unit_id, geometry)], "adm2": [...]} reporting layers
    pattern: ingest.dhs.survey_pattern output or None
    nearest_within_deg: people outside every ADM polygon go to the nearest unit within this distance
    Returns {"rows": long DataFrame, "counts": zone_counts table, "scale", "diagnostics"}.
    """
    t0 = time.time()
    row = world[(world["iso3"] == iso3) & (world["year"] == year)].iloc[0]
    grid = spatial.PopulationGrid(raster, strip_rows=strip_rows_for(raster, factor))
    blocks, btr = grid.block_sums(factor)
    urban, thr = spatial.classify_urban_blocks(blocks, btr, row["prop_u"] / 100)
    layers = dict(adm)
    if pattern:
        layers["dhs"] = pattern["zones"]
    counts = grid.zone_counts(layers, urban_blocks=urban, factor=factor, fill_edges=True,
                              nearest_within_deg=nearest_within_deg)
    if counts.empty:
        raise ValueError(f"no population in {Path(raster).name}")
    counts["zone"] = counts["dhs"] if pattern else None
    world_pop = float(counts["pop"].sum())
    diag = {"iso3": iso3, "year": year, "worldpop_total": world_pop, "jmp_total": float(row["pop_t"] * 1000),
            "urban_share_jmp": float(row["prop_u"]), "urban_density_threshold_per_km2": thr,
            "nearest_fill_deg": nearest_within_deg}
    for level in adm:
        diag[f"pop_outside_{level}_pct"] = 100 * float(counts.loc[counts[level].isna(), "pop"].sum()) / world_pop
    if pattern:
        diag.update({"pattern_survey": pattern["survey_id"], "pattern_year": pattern["year"],
                     "pattern_level": pattern["level"], "pattern_zones": len(pattern["zones"]),
                     "pop_outside_pattern_zones_pct": 100 * float(counts.loc[counts["dhs"].isna(), "pop"].sum()) / world_pop})

    frames, models = [], {}
    for service in FIT:
        national, sm, fallback = national_ladder(row, service)
        if national is None:
            diag[f"{service}_status"] = "no JMP urban/rural ladder"
            continue
        pat = pattern["patterns"].get(service) if pattern else None
        survey_national = None
        if pat is not None:
            prow = world[(world["iso3"] == iso3) & (world["year"] == min(max(pattern["year"], 2000), year))]
            survey_national = national_ladder(prow.iloc[0], service)[0] if len(prow) else None
        res = downscale.fit(counts, national, float(row["pop_t"] * 1000), zone_survey=pat,
                            survey_national=survey_national, rungs=list(FIT[service]))
        shares = split_safely_managed(res.shares, sm) if sm else res.shares
        flags = rung_flags(service, sm is not None)
        method = "dhs_pattern" if pat is not None else "urban_rural_only"
        for level in adm:
            frames.append(long_table(res, shares, level, flags).assign(geo_level=level, service=service, method=method))
        diag.update({f"{service}_method": method, f"{service}_max_margin_err_pp": res.diagnostics["max_margin_err_pp"],
                     f"{service}_has_safely_managed": sm is not None, f"{service}_area_fallback": ",".join(fallback)})
        models[service] = shares
        scale = res.scale

    if model_dir and models:
        _save_models(models, urban, btr, model_dir, iso3=iso3, year=year, raster=raster, factor=factor,
                     scale=scale, pattern=pattern, diag=diag)
    rows = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(rows):
        rows = rows.assign(iso3=iso3, year=year, pattern_survey=pattern["survey_id"] if pattern else None)
    diag["seconds"] = round(time.time() - t0, 1)
    return {"rows": rows, "counts": counts, "scale": world_pop and float(row["pop_t"] * 1000) / world_pop,
            "diagnostics": diag, "urban_blocks": urban, "block_transform": btr}


def _save_models(models: dict, urban: np.ndarray, btr, outdir: Path, *, iso3, year, raster, factor, scale,
                 pattern, diag) -> None:
    """One query model per service (see popserved.query), sharing the urban mask and zone polygons."""
    import rasterio
    from shapely.geometry import mapping

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    zones_path = outdir / "zones.geojson"
    feats = [{"type": "Feature", "properties": {"shapeName": z}, "geometry": mapping(g)}
             for z, g in (pattern["zones"] if pattern else [])]
    zones_path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    u = urban.astype("uint8")
    with rasterio.open(outdir / "urban_blocks.tif", "w", driver="GTiff", height=u.shape[0], width=u.shape[1],
                       count=1, dtype="uint8", crs="EPSG:4326", transform=btr, compress="deflate") as dst:
        dst.write(u, 1)
    for service, shares in models.items():
        d = outdir / f"model_{service}_{year}"
        d.mkdir(exist_ok=True)
        shares.to_csv(d / "shares.csv", index=False)
        (d / "urban_blocks.tif").unlink(missing_ok=True)
        (d / "urban_blocks.tif").symlink_to(Path("..") / "urban_blocks.tif")
        meta = {"iso3": iso3, "year": year, "rungs": sorted(shares["rung"].unique(), key=_rung_order(service)),
                "scale": scale, "block_factor": factor, "zone_layer": str(zones_path),
                "population_raster": str(raster), "pattern": pattern["survey_id"] if pattern else None,
                "diagnostics": {k: v for k, v in diag.items() if not k.startswith(("water_", "sanitation_", "hygiene_"))}}
        (d / "meta.json").write_text(json.dumps(meta, indent=2, default=float))


def _rung_order(service: str):
    order = ["safely_managed", "basic", "at_least_basic", "limited", "unimproved", "surface_water",
             "open_defecation", "no_facility"]
    return lambda r: order.index(r) if r in order else len(order)


def assign_points(lon: np.ndarray, lat: np.ndarray, layer: list[tuple[str, object]]) -> np.ndarray:
    """Unit id of the polygon containing each point (None outside every polygon)."""
    import shapely
    from shapely.geometry import shape

    geoms = [g if hasattr(g, "bounds") else shape(g) for _, g in layer]
    tree = shapely.STRtree(geoms)
    pt_idx, poly_idx = tree.query(shapely.points(lon, lat), predicate="within")
    out = np.full(len(lon), None, dtype=object)
    out[pt_idx] = np.array([layer[i][0] for i in poly_idx], dtype=object)
    return out
