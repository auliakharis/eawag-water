"""Merged records + regions + HRSL -> the map's files under derived/ui/<area>/:

water.pmtiles       kept records (layer points)
hex.pmtiles         H3 hexagons of the stats table (layer hex)
population.pmtiles  HRSL density (PNG tiles)
regions.pmtiles     countries and adm1 regions (layers countries, adm1)
regions.json        stats per country and adm1, settings, totals and the chunk index (meta)
chunks/<id>.bin.gz  population cells and modelled points per H3 res-3 parent, for the browser recompute
"""

import datetime as dt
import gzip
import json
import logging
import shutil
from pathlib import Path

import geopandas as gpd
import h3.api.basic_int as h3
import numpy as np
import pandas as pd

from water_core.config import Area, Data
from water_core.utils import atomic, digest, fingerprint, timed

from . import access, aggregate, config, population, raster, tiles
from .config import AVAILABILITY, BANDS, CHUNK_RES, GRID, HEX, INFRA, JMP, POP_RES, SCENARIOS, TYPES, cache, inputs, out

log = logging.getLogger(__name__)
COLUMNS = ["feature_id", "source", "feature_type", "layer", "availability", "jmp_class", "jmp_source",
           "who_abstraction", "potable", "name", "observed", "country", "region", "lon", "lat", "kept",
           "duplicate_of", "dup_rule"]  # fmt: skip


def read_records(path: Path, area: Area) -> pd.DataFrame:
    """Kept records of the area, with members (ids of the cross-source duplicates they represent), model type code
    and default capacity."""
    filters = [("country", "in", sorted(area.countries))] if area.countries else None
    df = pd.read_parquet(path, columns=COLUMNS, filters=filters)
    cross = df[df.dup_rule.str.startswith("cross_source", na=False)]
    members = cross.groupby("duplicate_of").feature_id.agg(lambda s: ";".join(sorted(s)[:10]))
    kept = df[df.kept].drop(columns=["kept", "duplicate_of", "dup_rule"]).reset_index(drop=True)
    kept["members"] = kept.feature_id.map(members)
    kept["observed"] = kept.observed.str[:10]
    kept["name"] = kept.name.str[:80]
    kept["code"] = access.type_code(kept)
    kept["capacity"] = pd.Series(access.capacity(kept.code.to_numpy())).astype("Int64")
    return kept


def read_regions(path: Path, area: Area) -> gpd.GeoDataFrame:
    filters = [("country", "in", sorted(area.countries))] if area.countries else None
    return gpd.read_parquet(path, filters=filters).to_crs(4326).reset_index(drop=True)


def country_names(path: Path, codes) -> dict[str, str]:
    names = pd.read_csv(path, keep_default_na=False).set_index("country").name if path.is_file() else {}
    return {c: names.get(c, c) for c in codes}


def stats(t: pd.DataFrame, info: pd.DataFrame) -> dict:
    """{id: {info..., fields...}} with population rounded."""
    t = t.round().astype("int64")
    return {k: {**info.loc[k].to_dict(), **t.loc[k].to_dict()} for k in t.index}


def keys(cells) -> np.ndarray:
    """Digits 4-9 of res-9 H3 ids (bits 18-35): the cell within its res-3 parent (POP_RES 9, CHUNK_RES 3)."""
    assert (POP_RES, CHUNK_RES) == (9, 3), "keys and ui/src/model.ts decode assume res 9 cells in res 3 chunks"
    return (np.asarray(cells, np.uint64) >> np.uint64(18) & np.uint64(0x3FFFF)).astype(np.uint32)


def index_of(col: pd.Series, values) -> np.ndarray:
    """Index of each value in values, 255 if absent."""
    return pd.Index(values).get_indexer(col).astype(np.uint8)


def write_chunks(cells: pd.DataFrame, points: pd.DataFrame, folder: Path) -> list:
    """chunks/<H3 res-3 id>.bin.gz: the population cells (chunk, key, pop, region, lon, lat; sorted by chunk, key)
    and points (chunk, lon, lat, type, av, src, jmp, recent) under each res-3 parent. gzip of: uint32 n (cells),
    m (points); m float64 lon, m float64 lat; n uint32 keys (digits 4-9 of the res-9 id) as deltas; n float32 pop;
    n uint16 region; m uint8 each of type, av, src, jmp, recent. Returns [[id, bytes, w, s, e, n]], bbox of content."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    cg, pg, index = dict(list(cells.groupby("chunk"))), dict(list(points.groupby("chunk"))), []
    for ch in sorted(cg.keys() | pg.keys()):
        c, p = cg.get(ch, cells[:0]), pg.get(ch, points[:0])
        key = c.key.to_numpy(np.uint32)
        parts = [np.array([len(c), len(p)], np.uint32), p.lon.to_numpy(float), p.lat.to_numpy(float),
                 np.diff(key, prepend=np.uint32(0)), c["pop"].to_numpy(np.float32), c.region.to_numpy(np.uint16),
                 p[["type", "av", "src", "jmp", "recent"]].to_numpy(np.uint8).T.ravel()]  # fmt: skip
        blob = gzip.compress(b"".join(a.tobytes() for a in parts), 9, mtime=0)
        name = h3.int_to_str(int(ch))
        (folder / f"{name}.bin.gz").write_bytes(blob)
        lon, lat = np.r_[c.lon, p.lon], np.r_[c.lat, p.lat]
        bbox = np.r_[np.floor([lon.min() * 1e4, lat.min() * 1e4]), np.ceil([lon.max() * 1e4, lat.max() * 1e4])] / 1e4
        index.append([name, len(blob), *bbox.tolist()])
    return index


def run(data: Data, area: Area) -> Path:
    paths, dest, tmp = inputs(data, area), out(data, area), cache(data, area)
    with timed("read"):
        records, regions = read_records(paths["water"], area), read_regions(paths["regions"], area)
    code = records.code.to_numpy()
    log.info("%d kept records, %d regions, model types %s", len(records), len(regions),
             dict(zip(TYPES, np.bincount(code, minlength=len(TYPES)).tolist(), strict=True)))  # fmt: skip
    key = digest(*(fingerprint(paths[k]) for k in ("water", "regions", "hrsl")), str(POP_RES))
    cached = tmp / f"cells_{key}.parquet"  # with the density grids: a rerun skips the HRSL pass
    if cached.is_file() and all((tmp / f"density_{g}.tif").is_file() for g in GRID):
        units = pd.read_parquet(cached)
    else:
        with timed("population cells"):
            units = population.run(paths["hrsl"], regions, tmp)
        with atomic(cached) as f:
            units.to_parquet(f)
    log.info("%d population cells, population %.0f", len(units), units["pop"].sum())

    with timed("access model"):
        lon, lat = access.centroids(units.cell.to_numpy())
        cells, pts = access.xyz(lon, lat), access.xyz(records.lon, records.lat)
        pop = units["pop"].to_numpy(float)
        fields, bands = {"pop": pop}, {}
        for s in SCENARIOS:
            ok = np.ones(len(records), bool) if s == "all" else (records.availability != "non_functional").to_numpy()
            m = access.model(cells, pop, pts, code, ok)
            bands |= {f"{k}_{s}": m.pop(f"band_{k}") for k in ("ap", "inf")}
            fields |= {f"pop_{k}_{s}": v for k, v in m.items()}
        del cells, pts

    region = pd.Index(regions.iso).get_indexer(records.region)
    if (region < 0).any():
        raise ValueError(f"{(region < 0).sum()} records outside the regions, e.g. {records.region[region < 0][:3]}")
    since, sources = aggregate.recent_since(dt.date.today()), sorted(records.source.unique())
    with timed("stats"):
        count_cols = aggregate.counts(records, sources, since)
        t = aggregate.table(units, fields, records, region, count_cols, bands)
        del fields, bands
        reg, cell = t.index.get_level_values("region"), t.index.get_level_values("cell")
        by_region = aggregate.rollup(t, regions.iso.to_numpy()[reg])
        by_country = aggregate.rollup(t, regions.country.to_numpy()[reg])
        hexes = t.drop(columns=aggregate.DIST)  # not in hex.pmtiles
        levels = {res: (aggregate.rollup(hexes, aggregate.parent(cell, res)), z) for res, z in HEX.items()}

    regions["bbox"] = [[round(v, 4) for v in b] for b in regions.geometry.bounds.to_numpy()]
    countries = regions.dissolve("country", as_index=False)  # not a clean coverage: no method="coverage"
    countries["bbox"] = [[round(v, 4) for v in b] for b in countries.geometry.bounds.to_numpy()]
    countries["iso"] = countries.country
    countries["name"] = countries.country.map(country_names(paths["names"], countries.country))
    totals = t.sum().round().astype("int64").to_dict()
    meta = {
        "area": area.name, "generated": dt.date.today().isoformat(), "fields": list(t.columns), "sources": sources,
        "scenarios": list(SCENARIOS), "bands": list(BANDS), "types": list(TYPES), "ap_classes": list(config.AP_CLASSES),
        "as_class": config.AS_CLASS,
        "assumptions": {k: dict(zip(("radius", "cap", "on"), v, strict=True)) for k, v in config.ASSUMPTIONS.items()},
        "availability": list(AVAILABILITY), "jmp": list(JMP), "recent_since": since, "pop_res": POP_RES,
        "chunk_res": CHUNK_RES, "hex": {str(r): z for r, z in HEX.items()}, "population_ramp": raster.RAMP,
        "bounds": list(regions.total_bounds), "totals": totals, "kept_records": len(records),
        "regions": regions.iso.tolist(),
    }  # fmt: skip
    with timed("files"):
        cell_rows = pd.DataFrame({"chunk": aggregate.parent(units.cell, CHUNK_RES), "key": keys(units.cell),
                                  "pop": units["pop"], "region": units.region, "lon": lon, "lat": lat})  # fmt: skip
        point_rows = pd.DataFrame({
            "chunk": [h3.latlng_to_cell(a, b, CHUNK_RES) for a, b in zip(records.lat, records.lon, strict=True)],
            "lon": records.lon, "lat": records.lat, "type": code, "av": index_of(records.availability, AVAILABILITY),
            "src": index_of(records.source, sources), "jmp": index_of(records.jmp_class, JMP),
            "recent": count_cols.n_recent})  # fmt: skip
        meta["chunks"] = write_chunks(cell_rows, point_rows, dest / "chunks")
        del cell_rows, point_rows
        doc = {"meta": meta, "countries": stats(by_country, countries.set_index("iso")[["name", "bbox"]]),
               "adm1": stats(by_region, regions.set_index("iso")[["name", "country", "bbox"]])}  # fmt: skip
        with atomic(dest / "regions.json") as f:
            f.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False))
        tiles.regions(regions, countries, dest / "regions.pmtiles", tmp)
        tiles.hexagons(levels, dest / "hex.pmtiles", tmp)
        tiles.points(records, dest / "water.pmtiles", tmp)
        grids = {name: tmp / f"density_{name}.tif" for name in GRID}
        with atomic(dest / "population.pmtiles") as f:
            n = raster.write(grids, regions.total_bounds, f)
        log.info("population.pmtiles: %d tiles", n)
    for p in sorted(dest.glob("*")):
        size = sum(f.stat().st_size for f in p.rglob("*")) if p.is_dir() else p.stat().st_size
        log.info("%s: %.1f MB", p.name, size / 2**20)
    sizes = [c[1] for c in meta["chunks"]]
    log.info("%d chunks, total %.1f MB, largest %.2f MB", len(sizes), sum(sizes) / 2**20, max(sizes) / 2**20)
    pct = {k: round(100 * v / max(totals["pop"], 1), 2) for k, v in totals.items() if k.startswith("pop_")}
    inf = {t: totals[f"n_inf_{t}"] for t in INFRA}
    log.info("population %d, %% of it: %s; access points %d, infrastructure %s", totals["pop"], pct, totals["n"], inf)
    return dest
