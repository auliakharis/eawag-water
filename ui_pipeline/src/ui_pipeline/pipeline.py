"""Merged records + regions + HRSL (+ GHS-SMOD, GHS-POP, JMP) -> the map's files (outputs.map of paths.yaml):

water.pmtiles       kept records (layer points)
hex.pmtiles         H3 hexagons of the stats table (layer hex)
population.pmtiles  HRSL density (PNG tiles)
regions.pmtiles     countries and adm1 regions (layers countries, adm1)
regions.json        stats per country and adm1, settings, the layer catalogue, totals and the chunk index (meta)
chunks/<id>.bin.gz  population cells and modelled points per H3 res-3 parent, for the browser recompute
vlm/                photo checks of mWater records, by map point (vlm.py; if vlm_results.csv exists)

The uncertainty layer (uncertainty.py) adds Monte Carlo draws of the hybrid to the stats table: additive per draw,
their quantiles computed per unit after every rollup.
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

from water_core.config import Area
from water_core.utils import atomic, digest, fingerprint, timed

from . import (
    access,
    aggregate,
    catalog,
    config,
    downscale,
    hazard,
    hybrid,
    jmp,
    population,
    raster,
    tiles,
    uncertainty,
    vlm,
)
from .config import (
    AVAILABILITY,
    BANDS,
    CHUNK_RES,
    GRID,
    HEX,
    HYBRID_SCENARIOS,
    INFRA,
    JMP,
    POP_RES,
    SCENARIOS,
    TYPES,
)
from .paths import Paths

log = logging.getLogger(__name__)
COLUMNS = ["feature_id", "source", "feature_type", "layer", "availability", "jmp_class", "jmp_source",
           "who_abstraction", "potable", "name", "observed", "country", "region", "lon", "lat", "kept",
           "duplicate_of", "dup_rule", "photo_check", "photo_refined"]  # fmt: skip


def read_records(path: Path, area: Area) -> pd.DataFrame:
    """Kept records of the area, with members (ids of the cross-source duplicates they represent), seen (`;`-joined
    sources of the record and its members: the capture history of uncertainty.completeness), model type code and
    default capacity."""
    filters = [("country", "in", sorted(area.countries))] if area.countries else None
    df = pd.read_parquet(path, columns=COLUMNS, filters=filters)
    cross = df[df.dup_rule.str.startswith("cross_source", na=False)]
    members = cross.groupby("duplicate_of").feature_id.agg(lambda s: ";".join(sorted(s)[:10]))
    others = cross.groupby("duplicate_of").source.agg(set).to_dict()
    kept = df[df.kept].drop(columns=["kept", "duplicate_of", "dup_rule"]).reset_index(drop=True)
    kept["members"] = kept.feature_id.map(members)
    kept["seen"] = [
        ";".join(sorted({s, *others.get(f, ())})) for s, f in zip(kept.source, kept.feature_id, strict=True)
    ]
    kept["observed"] = kept.observed.str[:10]
    kept["name"] = kept.name.str[:80]
    kept["code"] = access.type_code(kept)
    kept["capacity"] = pd.Series(access.capacity(kept.code.to_numpy())).astype("Int64")
    return kept


def read_regions(path: Path, area: Area) -> gpd.GeoDataFrame:
    """The area's regions in WGS84; area_km2 where the file has none (e.g. a country's "rest"): from the geometry in
    the area's equal-area CRS."""
    filters = [("country", "in", sorted(area.countries))] if area.countries else None
    regions = gpd.read_parquet(path, filters=filters).reset_index(drop=True)
    missing = regions.area_km2.isna()
    regions.loc[missing, "area_km2"] = regions[missing].geometry.to_crs(area.equal_area_crs).area / 1e6
    return regions.to_crs(4326)


def country_names(path: Path | None, codes) -> dict[str, str]:
    names = pd.read_csv(path, keep_default_na=False).set_index("country").name if path and path.is_file() else {}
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


def cached(path: Path, make) -> pd.DataFrame:
    """The parquet at path, else make() written there."""
    if path.is_file():
        return pd.read_parquet(path)
    df = make()
    with atomic(path) as f:
        df.to_parquet(f)
    return df


def legacy_fields(cells: np.ndarray, pop: np.ndarray, pts: np.ndarray, records: pd.DataFrame):
    """Nearest-point model (access.py) per scenario: population fields and distance bands per cell."""
    fields, bands = {}, {}
    for s in SCENARIOS:
        ok = np.ones(len(records), bool) if s == "all" else (records.availability != "non_functional").to_numpy()
        m = access.model(cells, pop, pts, records.code.to_numpy(), ok)
        bands |= {f"{k}_{s}": m.pop(f"band_{k}") for k in ("ap", "inf")}
        fields |= {f"pop_{k}_{s}": v for k, v in m.items()}
    return fields, bands


def jmp_fields(pop: np.ndarray, country: np.ndarray, table: pd.DataFrame) -> dict:
    """Inputs of the hybrid model: pop_jmp (population of the countries with a JMP estimate), pop_jmp_basal (people
    at the country's national at-least-basic share; not located within the country)."""
    has = ~np.isnan(jmp.national(table, country, "basal"))
    return {"pop_jmp": np.where(has, pop, 0.0),
            "pop_jmp_basal": np.nan_to_num(jmp.national(table, country, "basal") * pop) * has}  # fmt: skip


def prem_fields(z: np.ndarray, pop: np.ndarray, country: np.ndarray, pop_jmp: np.ndarray, table: pd.DataFrame):
    """People with an improved source on premises per cell: JMP's national share downscaled along density
    (downscale.py) at the best steepness (pop_prem) and the ends of its range (pop_prem_lo, pop_prem_hi); the fit."""
    f = downscale.fit(downscale.bins(z, pop, country, table.prop_u), table)
    out = {}
    for suffix, b in (("", f.b), ("_lo", f.b_lo), ("_hi", f.b_hi)):
        out[f"pop_prem{suffix}"] = np.nan_to_num(downscale.shares(b, z, pop, country, table.imp_prem_t) * pop) * (
            pop_jmp > 0
        )
    log.info("on premises downscaled along density: steepness %.2f (range %.2f-%.2f), JMP urban / rural RMSE %.1f pp "
             "(flat %.1f pp)", f.b, f.b_lo, f.b_hi, 100 * f.rmse, 100 * f.rmse_flat)  # fmt: skip
    return out, f


def hybrid_fields(cells: np.ndarray, pts: np.ndarray, records: pd.DataFrame, pop: np.ndarray, pop_jmp: np.ndarray,
                  prem: dict[str, np.ndarray]) -> tuple[dict, dict]:  # fmt: skip
    """Hybrid model (hybrid.py) per scenario: pop_h_<off|full|none>_<s> (people, 0 outside the JMP countries) with
    the best downscaling of on-premises water, pop_h_off_<s>_<lo|hi> with the ends of its range (prem: suffix ->
    people on premises per cell); its settings. The people of the countries without JMP draw on the points with no
    water on premises."""
    reach = {s: hybrid.reach(**walk) for s, (_, walk) in HYBRID_SCENARIOS.items()}
    code = records.code.to_numpy()
    cap = {s: hybrid.supply(records, code, unknown) for s, (unknown, _) in HYBRID_SCENARIOS.items()}
    demand = {k.removeprefix("pop_prem"): np.where(pop_jmp > 0, pop_jmp - v, pop) for k, v in prem.items()}
    m = {k: v for k, v in hybrid.model(cells, demand, pts, cap, reach).items()
         if not k.endswith(("_lo", "_hi")) or k.startswith("off_")}  # fmt: skip
    info = {"reach_m": {s: round(r) for s, r in reach.items()},
            "walk": {s: walk for s, (_, walk) in HYBRID_SCENARIOS.items()},
            "unknown": {s: u for s, (u, _) in HYBRID_SCENARIOS.items()},
            "supply": {s: round(float(c.sum())) for s, c in cap.items()},
            "capacity": {c: config.ASSUMPTIONS[c][1] for c in config.AP_CLASSES},
            "rounds": config.ROUNDS, "shrink": config.SHRINK}  # fmt: skip
    return {f"pop_h_{k}": np.where(pop_jmp > 0, v, 0.0) for k, v in m.items()}, info


def run(where: Paths, area: Area) -> Path:
    paths, dest, tmp = where.inputs, where.out, where.cache
    with timed("read"):
        records, regions = read_records(paths["water"], area), read_regions(paths["regions"], area)
        table = jmp.read(paths["jmp"])
        hz, hazard_info = hazard.levels(paths.get("hazard"), regions)
    code = records.code.to_numpy()
    log.info("%d kept records, %d regions, model types %s", len(records), len(regions),
             dict(zip(TYPES, np.bincount(code, minlength=len(TYPES)).tolist(), strict=True)))  # fmt: skip
    key = digest(*(fingerprint(paths[k]) for k in ("water", "regions", "hrsl")), str(POP_RES))
    if all((tmp / f"density_{g}.tif").is_file() for g in GRID):  # with the density grids: a rerun skips the HRSL pass
        units = cached(tmp / f"cells_{key}.parquet", lambda: population.run(paths["hrsl"], regions, tmp))
    else:
        with timed("population cells"):
            units = population.run(paths["hrsl"], regions, tmp)
        with atomic(tmp / f"cells_{key}.parquet") as f:
            units.to_parquet(f)
    log.info("%d population cells, population %.0f", len(units), units["pop"].sum())
    key2 = digest(*(fingerprint(paths[k]) for k in ("regions", "ghs_pop")), str(max(HEX)))
    with timed("GHS-POP"):
        ghs = cached(tmp / f"ghs_{key2}.parquet", lambda: population.second(paths["ghs_pop"], regions, max(HEX)))
    ghs = ghs.set_index(["cell", "region"]).rename(columns={"pop": "pop_ghs"})

    lon, lat = access.centroids(units.cell.to_numpy())
    country = regions.country.to_numpy()[units.region.to_numpy()]
    pop = units["pop"].to_numpy(float)
    with timed("access models"):
        cells, pts = access.xyz(lon, lat), access.xyz(records.lon, records.lat)
        fields = {"pop": pop}
        legacy, bands = legacy_fields(cells, pop, pts, records)
        fields |= legacy | jmp_fields(pop, country, table) | hazard.pop_fields(pop, units.region.to_numpy(), hz)
        z = downscale.density(tmp / "density_30s.tif", lon, lat)
        prem, fit = prem_fields(z, pop, country, fields["pop_jmp"], table)
        fields |= prem
        h, hybrid_info = hybrid_fields(cells, pts, records, pop, fields["pop_jmp"], prem)
        hybrid_info["downscaling"] = fit.info() | {"by_density": by_density(z, pop, prem["pop_prem"])}
        fields |= h
    with timed(f"uncertainty ({config.UNC_DRAWS} draws)"):
        row_of, row_index = uncertainty.rows(units.cell.to_numpy(), units.region.to_numpy(), max(HEX))
        unc, unc_info = uncertainty.run(cells, pts, records, pop, country, z, fields["pop_jmp"], table, fit, row_of,
                                        len(row_index))  # fmt: skip
        unc = pd.DataFrame(unc, index=row_index)
        del cells, pts, legacy, h, row_of

    region = pd.Index(regions.iso).get_indexer(records.region)
    if (region < 0).any():
        raise ValueError(f"{(region < 0).sum()} records outside the regions, e.g. {records.region[region < 0][:3]}")
    since, sources = aggregate.recent_since(dt.date.today()), sorted(records.source.unique())
    with timed("stats"):
        count_cols = aggregate.counts(records, sources, since).join(hazard.point_counts(records, region, hz))
        t = aggregate.table(units, fields, records, region, count_cols, bands, ghs.join(unc, how="outer"))
        del fields, bands, unc
        derived = set(uncertainty.QUANT)  # per unit, after the rollups
        if missing := sorted(
            (catalog.used() | set(uncertainty.DRAWS)) - set(t.columns) - set(catalog.jmp_fields()) - derived
        ):
            raise ValueError(f"catalogue fields not computed: {missing}")
        reg, cell = t.index.get_level_values("region"), t.index.get_level_values("cell")
        by_region = uncertainty.quantiles(aggregate.rollup(t, regions.iso.to_numpy()[reg]))
        by_country = uncertainty.quantiles(aggregate.rollup(t, regions.country.to_numpy()[reg]))
        hexes = t[sorted(((catalog.hex_fields() - derived) | set(uncertainty.DRAWS)) & set(t.columns))]
        levels = {res: (uncertainty.quantiles(aggregate.rollup(hexes, aggregate.parent(cell, res)), drop=True), z)
                  for res, z in HEX.items()}  # fmt: skip
    check_jmp(by_country, table)
    people = jmp.people(table, catalog.JMP_INDICATORS)  # the JMP layer: per country, JMP's own population
    by_country = by_country.join(people.reindex(by_country.index).fillna(0)[catalog.jmp_fields()])

    regions["bbox"] = [[round(v, 4) for v in b] for b in regions.geometry.bounds.to_numpy()]
    countries = regions.dissolve("country", as_index=False)  # not a clean coverage: no method="coverage"
    countries["bbox"] = [[round(v, 4) for v in b] for b in countries.geometry.bounds.to_numpy()]
    countries["iso"] = countries.country
    countries["name"] = countries.country.map(country_names(paths.get("names"), countries.country))
    countries["area_km2"] = countries.country.map(regions.groupby("country").area_km2.sum())
    whole = uncertainty.quantiles(by_country.drop(columns=list(uncertainty.QUANT)).sum().to_frame().T)
    totals = whole.iloc[0].round().astype("int64").to_dict()
    known = table.reindex(sorted(set(regions.country)))
    meta = {
        "area": area.name, "generated": dt.date.today().isoformat(), "fields": list(by_country.columns), "sources": sources,
        "scenarios": list(SCENARIOS), "bands": list(BANDS), "types": list(TYPES), "ap_classes": list(config.AP_CLASSES),
        "as_class": config.AS_CLASS,
        "assumptions": {k: dict(zip(("radius", "cap", "on"), v, strict=True)) for k, v in config.ASSUMPTIONS.items()},
        "availability": list(AVAILABILITY), "jmp": list(JMP), "recent_since": since, "pop_res": POP_RES,
        "chunk_res": CHUNK_RES, "hex": {str(r): z for r, z in HEX.items()}, "population_ramp": raster.RAMP,
        "bounds": list(regions.total_bounds), "totals": totals, "kept_records": len(records),
        "regions": regions.iso.tolist(), "layers": catalog.LAYERS, "hybrid": hybrid_info, "hazard": hazard_info,
        "uncertainty": unc_info,
        "jmp_source": {"file": paths["jmp"].name, "total_only": jmp.total_only(known, "basal"),
                       "missing": sorted(known.index[known.basal_t.isna()]),
                       "countries": {c: {"year": int(r.year), "pop_t": round(r.pop_t), "prop_u": round(r.prop_u, 1)}
                                     for c, r in known.dropna(subset=["basal_t"]).iterrows()}},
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
        doc = {"meta": meta, "countries": stats(by_country, countries.set_index("iso")[["name", "bbox", "area_km2"]]),
               "adm1": stats(by_region, regions.set_index("iso")[["name", "country", "bbox", "area_km2"]])}  # fmt: skip
        with atomic(dest / "regions.json") as f:
            f.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
        tiles.regions(regions, countries, dest / "regions.pmtiles", tmp)
        tiles.hexagons(levels, dest / "hex.pmtiles", tmp)
        tiles.points(records, dest / "water.pmtiles", tmp)
        grids = {name: tmp / f"density_{name}.tif" for name in GRID}
        with atomic(dest / "population.pmtiles") as f:
            n = raster.write(grids, config.POP_ZOOMS, regions.total_bounds, f, meta={
                "name": "population", "attribution": "HRSL © Meta, CIESIN", "units": "people per km2",
                "ramp": [[d, c] for d, c in raster.RAMP]})  # fmt: skip
        log.info("population.pmtiles: %d tiles", n)
        smod = raster.warp_smod(paths["smod"], regions.total_bounds, tmp / "smod_30s.tif")
        with atomic(dest / "smod.pmtiles") as f:
            n = raster.write({"smod": smod}, config.SMOD_ZOOMS, regions.total_bounds, f, kind="smod", meta={
                "name": "GHS-SMOD 2025", "attribution": "GHS-SMOD R2023A © European Commission, JRC"})  # fmt: skip
        log.info("smod.pmtiles: %d tiles", n)
        if (csv := paths.get("vlm")) and csv.is_file():
            vlm.write(csv, paths["water"], area, dest)
    for p in sorted(dest.glob("*")):
        size = sum(f.stat().st_size for f in p.rglob("*")) if p.is_dir() else p.stat().st_size
        log.info("%s: %.1f MB", p.name, size / 2**20)
    sizes = [c[1] for c in meta["chunks"]]
    log.info("%d chunks, total %.1f MB, largest %.2f MB", len(sizes), sum(sizes) / 2**20, max(sizes) / 2**20)
    summary(totals)
    return dest


def by_density(z: np.ndarray, pop: np.ndarray, prem: np.ndarray) -> list:
    """[[upper bound of the 1 km density band (people / km2), on-premises share %]] of the downscaling."""
    edges = [10, 100, 300, 1000, 3000, np.inf]
    band = np.searchsorted(np.log10(edges), z, side="right")
    num, den = np.bincount(band, prem, len(edges)), np.bincount(band, pop, len(edges))
    return [
        [None if np.isinf(e) else e, round(100 * n / d, 1) if d else None]
        for e, n, d in zip(edges, num, den, strict=True)
    ]


def check_jmp(by_country: pd.DataFrame, table: pd.DataFrame) -> None:
    """The hybrid's JMP inputs must give back each country's national values (the downscaled on-premises share at
    every steepness)."""
    c = by_country[by_country.pop_jmp > 0]
    for f, col in [("pop_jmp_basal", "basal_t"), *((f"pop_prem{k}", "imp_prem_t") for k in ("", "_lo", "_hi"))]:
        diff = (100 * c[f] / c.pop_jmp - table[col].reindex(c.index)).abs()
        log.info("%s per cell vs JMP national %s: max |diff| %.2f pp (%s)", f, col, diff.max(), diff.idxmax())


def summary(totals: dict) -> None:
    jmp_pct = lambda f: round(100 * totals[f] / max(totals["pop_jmp"], 1), 1)  # noqa: E731
    log.info("population %d (GHS-POP %d, JMP %d)", totals["pop"], totals["pop_ghs"], totals["jmp_pop"])
    for s in SCENARIOS:
        log.info("nearest point (v1) %s: served %.1f %%", s,
                 100 * (totals[f"pop_served_ap_{s}"] + totals[f"pop_served_inf_{s}"]) / max(totals["pop"], 1))  # fmt: skip
    for s in HYBRID_SCENARIOS:
        log.info("hybrid (v2) %s: at least basic %.1f %% (on premises %.1f %%)", s,
                 jmp_pct("pop_prem") + jmp_pct(f"pop_h_off_{s}"), jmp_pct("pop_prem"))  # fmt: skip
    log.info("uncertainty: at least basic %.1f %% (90 %% interval %.1f-%.1f %%), estimated unmapped access points %d",
             *(jmp_pct(q) for q in ("pop_mc_q50", "pop_mc_q05", "pop_mc_q95")), totals[uncertainty.MISSING])  # fmt: skip
    log.info("JMP at least basic %.1f %% (HRSL-weighted), %.1f %% (JMP-weighted); access points %d, infrastructure %s", jmp_pct("pop_jmp_basal"),
             100 * totals["jmp_basal"] / max(totals["jmp_pop"], 1), totals["n"], {t: totals[f"n_inf_{t}"] for t in INFRA})  # fmt: skip
