"""Builds the shared admin regions (`water_core.regions`): the admin_level=4 regions of each country, clipped to it,
plus one region for any uncovered rest, so regions tile the countries.

`geometry` includes territorial waters, so coastal features are assigned; `area_km2` is the land area only.
Relations that cannot be assembled (clipped extracts, broken relations) are rebuilt by `_repair`.
"""

import json
import logging

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import shapely
from shapely.geometry import LineString, Polygon

from water_core.utils import atomic, fingerprint, timed

from . import pbf
from .backends import get_backend
from .config import Context
from .tags import Sel

log = logging.getLogger(__name__)

ADMIN = [Sel("admin_level", frozenset({"2", "4"}), "r")]
UNCODED_COUNTRIES = {5441968: "EH"}  # admin_level=2 relations without ISO3166-1: Sahrawi Republic
MIN_REST = 0.01  # a rest with less land than this share of its country gets no area (mostly sea)
LAT_MAX = 85.0  # extent of the Web Mercator land polygons


def _polygon(outer: list[LineString], inner: list[LineString]):
    """Polygon from ring members, closing gaps between open chains with straight lines."""
    holes = shapely.polygonize(inner)
    merged = shapely.line_merge(shapely.MultiLineString(outer))
    parts = list(getattr(merged, "geoms", [merged]))
    rings = [Polygon(p.coords) for p in parts if p.is_closed]
    chains = [list(p.coords) for p in parts if not p.is_closed and not p.is_empty]
    while chains:  # attach the chain whose end is nearest
        ring = chains.pop(0)
        while chains:
            end = shapely.Point(ring[-1])
            i, rev = min(
                ((i, r) for i in range(len(chains)) for r in (False, True)),
                key=lambda ir: end.distance(shapely.Point(chains[ir[0]][-1 if ir[1] else 0])),
            )
            c = chains.pop(i)
            ring += c[::-1] if rev else c
        rings.append(Polygon(ring))
    return shapely.make_valid(shapely.unary_union(rings)).difference(holes)


def _repair(path, relation_ids: set[int]) -> dict:
    """Rebuild relations from their member ways (one pass for members, one for way geometries)."""
    members = {}
    for rel in osmium.FileProcessor(str(path), osmium.osm.RELATION).with_filter(osmium.filter.IdFilter(relation_ids)):
        outer = [m.ref for m in rel.members if m.type == "w" and m.role in ("outer", "")]
        inner = [m.ref for m in rel.members if m.type == "w" and m.role == "inner"]
        members[rel.id] = outer, inner
    way_ids = {w for outer, inner in members.values() for w in (*outer, *inner)}
    ways = (
        osmium.FileProcessor(str(path), osmium.osm.NODE | osmium.osm.WAY)
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
        .with_filter(osmium.filter.IdFilter(way_ids))
    )
    lines = {}
    for w in ways:
        coords = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
        if len(coords) > 1:
            lines[w.id] = LineString(coords)
    return {
        rid: _polygon([lines[i] for i in outer if i in lines], [lines[i] for i in inner if i in lines])
        for rid, (outer, inner) in members.items()
    }


def _country(ctx: Context, rel_id: int, tags: dict) -> str | None:
    if tags.get("admin_level") == "2":
        code = tags.get("ISO3166-1") or tags.get("ISO3166-1:alpha2") or UNCODED_COUNTRIES.get(rel_id)
        return code if code and ctx.area.includes(code) else None


def _wanted(ctx: Context, rel_id: int, tags: dict) -> bool:
    iso2 = tags.get("ISO3166-2", "")
    level4 = tags.get("admin_level") == "4" and (not iso2 or ctx.area.includes(iso2[:2]))
    return tags.get("boundary") == "administrative" and bool(_country(ctx, rel_id, tags) or level4)


def _boundaries(ctx: Context, admin_pbf) -> pd.DataFrame:
    """Level 2 and 4 boundary relations of the area: id, tags, geometry."""
    parquet = get_backend(ctx).to_parquet(admin_pbf, {"boundary": ["administrative"]})
    admin = gpd.read_parquet(parquet, columns=["feature_id", "geometry"])
    admin = admin[admin.feature_id.str.startswith("relation/") & admin.geom_type.isin(["Polygon", "MultiPolygon"])]
    built = dict(zip(admin.feature_id.str.removeprefix("relation/").astype(int), admin.geometry, strict=True))
    rows = []
    for rel in osmium.FileProcessor(str(admin_pbf), osmium.osm.RELATION):
        tags = dict(rel.tags)
        if _wanted(ctx, rel.id, tags):
            rows.append({"id": rel.id, "tags": tags, "geometry": built.get(rel.id)})
    # level-4 relations without an ISO code are only kept if assembled (their country is found spatially)
    broken = {
        r["id"]
        for r in rows
        if r["geometry"] is None and (r["tags"].get("ISO3166-2") or _country(ctx, r["id"], r["tags"]))
    }
    if broken:
        with timed(f"repairing {len(broken)} boundary relations"):
            repaired = _repair(admin_pbf, broken)
        for r in rows:
            if r["geometry"] is None:
                r["geometry"] = repaired.get(r["id"])
    out = pd.DataFrame([r for r in rows if r["geometry"] is not None], columns=["id", "tags", "geometry"])
    out["geometry"] = shapely.make_valid(out.geometry.to_numpy())
    return out[~shapely.is_empty(out.geometry.to_numpy())]


def _clip(geoms: np.ndarray, within: np.ndarray) -> np.ndarray:
    """Elementwise intersection, skipping geometries already inside."""
    shapely.prepare(within)
    out = geoms.copy()
    outside = ~shapely.covers(within, geoms)
    out[outside] = shapely.intersection(geoms[outside], within[outside])
    return shapely.make_valid(out)


def _level4(lvl4: gpd.GeoDataFrame, ctry: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Level-4 regions with their country (from the ISO code, else by location), clipped to it."""
    iso2 = lvl4.tags.map(lambda t: t.get("ISO3166-2", ""))
    pts = gpd.GeoDataFrame(geometry=lvl4.representative_point())
    hit = gpd.sjoin(pts, ctry.reset_index()[["country", "geometry"]], predicate="within")
    lvl4 = lvl4.assign(country=iso2.str[:2].where(iso2.str[:2].isin(ctry.index), hit.country.groupby(level=0).first()))
    lvl4["iso"] = iso2.where(iso2 != "", lvl4.country + "-r" + lvl4.id.astype(str))
    lvl4 = lvl4[lvl4.country.notna()].drop_duplicates("iso")
    lvl4["geometry"] = _clip(lvl4.geometry.values, ctry.geometry.loc[lvl4.country].values)
    return lvl4


def _rest(ctry: gpd.GeoDataFrame, lvl4: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Per country, the part not covered by its level-4 regions; overlapping claims go to the other country."""
    covered = lvl4.dissolve("country").geometry.reindex(ctry.index)
    geoms = ctry.geometry.values
    tree = shapely.STRtree(geoms)
    rest = []
    for i, (geom, cov) in enumerate(zip(geoms, covered, strict=True)):
        r = geom if cov is None else geom.difference(cov)
        others = [j for j in tree.query(r) if j != i] if not r.is_empty else []
        rest.append(r.difference(shapely.union_all(geoms[others])) if others else r)
    out = gpd.GeoDataFrame({"country": ctry.index, "name": ctry["name"].to_numpy()}, geometry=rest, crs=4326)
    whole = covered.isna().to_numpy()
    out["iso"] = np.where(whole, out.country, out.country + "-rest")
    out.loc[~whole, "name"] += " (rest)"
    return out[~out.is_empty]


def _tiles(geoms: np.ndarray, bounds: np.ndarray, deg: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cut geometries into a `deg` grid: pieces, their geometry index and their tile index."""
    x0, y0 = np.floor(bounds[:2] / deg) * deg
    xs, ys = np.meshgrid(np.arange(x0, bounds[2], deg), np.arange(y0, bounds[3], deg))
    xs, ys = xs.ravel(), ys.ravel()
    tile, idx = shapely.STRtree(geoms).query(shapely.box(xs, ys, xs + deg, ys + deg))
    pieces = np.array(
        [shapely.clip_by_rect(geoms[i], xs[t], ys[t], xs[t] + deg, ys[t] + deg) for i, t in zip(idx, tile, strict=True)]
    )
    keep = ~shapely.is_empty(pieces)
    return shapely.make_valid(pieces[keep]), idx[keep], tile[keep]


def land_km2(ctx: Context, gdf: gpd.GeoDataFrame, tile_deg: float = 2) -> pd.Series:
    """Land area (km²) of each polygon; both sides are cut into tiles first, so intersections stay small."""
    geoms = gdf.geometry.to_crs(4326).values
    x0, y0, x1, y1 = bounds = geoms.total_bounds
    window = gpd.GeoSeries([shapely.box(x0, max(y0, -LAT_MAX), x1, min(y1, LAT_MAX))], crs=4326).to_crs(3857)
    land = gpd.read_file(ctx.land, bbox=tuple(window.total_bounds)).to_crs(4326).geometry.values
    rp, ri, rt = _tiles(np.asarray(geoms), bounds, tile_deg)
    # OSM precision: reprojection noise (-99.99999999999999) leaves slivers at tile edges that clip_by_rect rejects
    lp, _, lt = _tiles(shapely.set_precision(np.asarray(land), 1e-7), bounds, tile_deg)
    a, b = shapely.STRtree(lp).query(rp, predicate="intersects")
    a, b = a[rt[a] == lt[b]], b[rt[a] == lt[b]]
    parts = gpd.GeoSeries(shapely.intersection(rp[a], lp[b]), crs=4326).to_crs(ctx.area.equal_area_crs)
    km2 = pd.Series(parts.area.to_numpy() / 1e6).groupby(ri[a]).sum()
    return km2.reindex(range(len(gdf)), fill_value=0).set_axis(gdf.index)


def _meta(ctx: Context):
    return ctx.data.regions(ctx.area.name).with_suffix(".json")


def build(ctx: Context) -> gpd.GeoDataFrame:
    path = ctx.data.regions(ctx.area.name)
    with timed(f"regions {ctx.area.name}"):
        admin_pbf = pbf.filtered(ctx.pbf, ADMIN, ctx.cache)
        b = _boundaries(ctx, admin_pbf)
        b["country"] = [_country(ctx, i, t) for i, t in zip(b.id, b.tags, strict=True)]
        b = gpd.GeoDataFrame(b.assign(name=b.tags.map(lambda t: t.get("name"))), crs=4326)
        if b.country.isna().all():
            raise RuntimeError(f"no admin_level=2 boundary of area {ctx.area.name!r} found in {ctx.pbf.name}")
        ctry = b[b.country.notna()].dissolve("country", aggfunc={"name": "first"})
        lvl4 = _level4(b[b.country.isna()], ctry)
        rest = _rest(ctry, lvl4)
        regions = gpd.GeoDataFrame(
            pd.concat([lvl4[["iso", "name", "country", "geometry"]], rest], ignore_index=True), crs=4326
        )
        regions["area_km2"] = land_km2(ctx, regions)
        country_land = regions.groupby("country").area_km2.transform("sum")
        small_rest = regions.iso.str.endswith("-rest") & (regions.area_km2 < MIN_REST * country_land)
        regions.loc[small_rest, "area_km2"] = np.nan
        regions = regions.sort_values("iso").reset_index(drop=True)
        with atomic(path) as tmp:
            regions.to_parquet(tmp)
        with atomic(_meta(ctx)) as tmp:  # written last: which source the regions come from
            tmp.write_text(json.dumps({"source": fingerprint(ctx.pbf)}))
    log.info("%d regions in %d countries", len(regions), regions.country.nunique())
    return regions


def load(ctx: Context) -> gpd.GeoDataFrame:
    """Cached regions, rebuilt if missing or built from another source extract."""
    meta, path = _meta(ctx), ctx.data.regions(ctx.area.name)
    fresh = path.exists() and meta.exists() and json.loads(meta.read_text())["source"] == fingerprint(ctx.pbf)
    return gpd.read_parquet(path) if fresh else build(ctx)
