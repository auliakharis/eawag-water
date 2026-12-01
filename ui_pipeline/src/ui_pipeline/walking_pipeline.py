"""Optional offline walking pass; cached rasters and additive stats feed the existing UI pipeline."""

import json
import logging
import math
import multiprocessing as mp
import os
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window
from scipy.spatial import cKDTree

from water_core.utils import atomic, digest, fingerprint, memory_bytes, timed

from . import config, walking, walking_population

log = logging.getLogger(__name__)
_state = {}


def input_fingerprints(paths) -> list[str]:
    """Include VRT dependencies, not only the unchanged HRSL VRT XML."""
    result = []
    for name, path in sorted(paths.items()):
        files = [path]
        if path.suffix.lower() == ".vrt":
            with rasterio.open(path) as src:
                files = [Path(f) for f in src.files]
        result.extend(f"{name}:{p.resolve()}:{fingerprint(p)}" for p in sorted(set(files)))
    return result


def problems(where, area) -> list[str]:
    from .pipeline import read_regions

    issues = []
    if area.name != "africa":
        issues.append("the MAP walking extension targets --area africa (all existing African regions)")
    paths = where.inputs
    if "friction" not in paths:
        return [*issues, "inputs.friction is required with --walking (set in the paths YAML)"]
    if not paths["regions"].is_file():
        return [*issues, f"regions missing: {paths['regions']}"]
    try:
        regions = read_regions(paths["regions"], area)
        info = walking.inspect(where.inputs["friction"], regions.total_bounds)
        pixels = info["core"][2] * info["core"][3]
        # Two native rasters, compressed per-window cache, HRSL stats, vector inputs and base pipeline.
        disk_gb = max(10, math.ceil(pixels * 32 / 2**30) + 10)
        folder = where.cache
        while not folder.exists():
            folder = folder.parent
        if shutil.disk_usage(folder).free < disk_gb * 2**30:
            issues.append(f"walking and UI output require a conservative {disk_gb} GiB free in {folder}")
        workers = config.WORKERS
        if not 1 <= workers <= 32:
            issues.append("UI_WORKERS must be between 1 and 32")
        if os.environ.get("SLURM_CPUS_PER_TASK") and workers > int(os.environ["SLURM_CPUS_PER_TASK"]):
            issues.append("UI_WORKERS exceeds SLURM_CPUS_PER_TASK")
        peak_gb = max(16, 6 + 2 * workers)
        available = memory_bytes(1.0)
        if available is not None and available < peak_gb * 2**30:
            issues.append(f"request at least {peak_gb} GiB SLURM memory for {workers} workers and existing UI models")
        log.info(
            "walking preflight: %d native pixels, halo %d, %d workers; budget >=%d GiB RAM / %d GiB disk",
            pixels,
            info["halo"],
            workers,
            peak_gb,
            disk_gb,
        )
        log.info(
            "walking input: %s; product %s; output %s", where.inputs["friction"], info["provenance"]["asset"], where.out
        )
        log.info(
            "walking source tiles: approximately %d; disk free %.1f GiB",
            math.ceil(info["core"][2] / walking.TILE) * math.ceil(info["core"][3] / walking.TILE),
            shutil.disk_usage(folder).free / 2**30,
        )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        issues.append(str(exc))
    return issues


def _route(win_tuple):
    win = Window(*win_tuple)
    s = _state
    dest = s["cache"] / f"{int(win.col_off)}_{int(win.row_off)}.npz"
    if dest.is_file():
        return dest
    if "src" not in s:
        s["src"] = rasterio.open(s["friction"])
        s["smod_src"] = rasterio.open(s["smod"])
        src = s["src"]
        # Existing GHS-SMOD open water (class 10) is an explicit barrier. No interpolation of classes.
        s["water"] = WarpedVRT(
            s["smod_src"],
            crs=src.crs,
            transform=src.transform,
            width=src.width,
            height=src.height,
            resampling=Resampling.nearest,
            nodata=0,
        )
    src = s["src"]
    ext = walking.expand(win, s["halo"], src.width, src.height)
    raw = src.read(1, window=ext, masked=True)
    walking.validate_values(raw)
    smod = s["water"].read(1, window=ext)
    water = smod == 10
    valid = ~np.ma.getmaskarray(raw) & np.isfinite(raw.data) & (raw.data > 0) & (smod > 0) & ~water
    f = np.where(valid, raw.data, np.inf)
    centre = [ext.row_off + ext.height / 2, ext.col_off + ext.width / 2]
    candidates = s["tree"].query_ball_point(centre, max(ext.height, ext.width) / 2 + 1, p=np.inf)
    rc = s["seeds"][candidates] - np.array([int(ext.row_off), int(ext.col_off)])
    rc = rc[(rc[:, 0] >= 0) & (rc[:, 0] < ext.height) & (rc[:, 1] >= 0) & (rc[:, 1] < ext.width)]
    dist = walking.accumulated_cost(f, rc, s["lengths"][int(ext.row_off) : int(ext.row_off + ext.height)])
    y, x = int(win.row_off - ext.row_off), int(win.col_off - ext.col_off)
    core = np.s_[y : y + int(win.height), x : x + int(win.width)]
    status = np.where(valid | water, np.isfinite(dist).astype(np.uint8), walking.UNKNOWN).astype(np.uint8)[core]
    minutes = np.where(valid | water, np.where(np.isfinite(dist), dist, -1), -9999).astype("float32")[core]
    in_core = rc[(rc[:, 0] >= y) & (rc[:, 0] < y + win.height) & (rc[:, 1] >= x) & (rc[:, 1] < x + win.width)]
    usable = int(valid[in_core[:, 0], in_core[:, 1]].sum())
    with atomic(dest) as tmp:
        with tmp.open("wb") as out:
            np.savez_compressed(out, status=status, minutes=minutes, source_pixels=len(in_core), usable_pixels=usable)
    return dest


def route(paths, regions, cache: Path, info, workers):
    """Read all source countries; spatially restrict only to the domain plus its proven halo."""
    core = Window(*info["core"])
    with rasterio.open(paths["friction"]) as src:
        lengths = walking.edge_lengths(src.transform, src.height)
        # Output includes halo too, preventing edge loss when sampling HRSL at region boundaries.
        domain = walking.expand(core, info["halo"], src.width, src.height)
        t = src.window_transform(domain)
        w, south, east, north = src.window_bounds(walking.expand(domain, info["halo"], src.width, src.height))
    columns = ["kept", "layer", "feature_type", "availability", "potable", "jmp_class", "lon", "lat"]
    filters = [("kept", "==", True), ("lon", ">=", w), ("lon", "<=", east), ("lat", ">=", south), ("lat", "<=", north)]
    records = pd.read_parquet(paths["water"], columns=columns, filters=filters)
    selected = records[walking.eligible(records)]
    source_audit = {
        "candidates": len(records),
        "eligible": len(selected),
        "types": selected.feature_type.value_counts().to_dict(),
        "availability": selected.availability.value_counts().to_dict(),
        "jmp_class": selected.jmp_class.value_counts().to_dict(),
        "potable": selected.potable.value_counts().to_dict(),
    }
    if not len(selected):
        raise ValueError("no eligible collection points in the Africa input; inspect the merged file")
    with rasterio.open(paths["friction"]) as src:
        rr, cc = rasterio.transform.rowcol(src.transform, selected.lon.to_numpy(), selected.lat.to_numpy())
    seeds = np.unique(np.column_stack([rr, cc]).astype(np.int32), axis=0)
    log.info("walking eligibility: %d / %d records, %d unique source pixels", len(selected), len(records), len(seeds))
    del records, selected
    tiles = cache / "tiles"
    tiles.mkdir(parents=True, exist_ok=True)
    _state.update(
        friction=paths["friction"],
        smod=paths["smod"],
        cache=tiles,
        halo=info["halo"],
        seeds=seeds,
        tree=cKDTree(seeds),
        lengths=lengths,
    )
    jobs = [
        Window(x.col_off + domain.col_off, x.row_off + domain.row_off, x.width, x.height)
        for x in walking.windows(int(domain.width), int(domain.height))
    ]
    profile = dict(
        driver="GTiff",
        width=int(domain.width),
        height=int(domain.height),
        count=1,
        crs="EPSG:4326",
        transform=t,
        tiled=True,
        compress="deflate",
        BIGTIFF="IF_SAFER",
    )
    coverage, travel = cache / "coverage.tif", cache / "one_way_minutes.tif"
    counts = np.zeros(2, dtype=np.int64)
    last_log = time.monotonic()
    try:
        with atomic(coverage) as cv, atomic(travel) as tm:
            with (
                rasterio.open(cv, "w", dtype="uint8", nodata=walking.UNKNOWN, **profile) as dst,
                rasterio.open(tm, "w", dtype="float32", nodata=-9999, **profile) as times,
                mp.get_context("fork").Pool(workers, maxtasksperchild=100) as pool,
            ):
                for i, (win, path) in enumerate(
                    zip(jobs, pool.imap(_route, [w.flatten() for w in jobs]), strict=True), 1
                ):
                    with np.load(path) as tile:
                        local = Window(
                            win.col_off - domain.col_off, win.row_off - domain.row_off, win.width, win.height
                        )
                        dst.write(tile["status"], 1, window=local)
                        times.write(tile["minutes"], 1, window=local)
                        counts += [int(tile["source_pixels"]), int(tile["usable_pixels"])]
                    if i % 50 == 0 or i == len(jobs) or time.monotonic() - last_log >= 30:
                        log.info("walking routes: %d / %d tiles", i, len(jobs))
                        last_log = time.monotonic()
                times.update_tags(
                    units="minutes one way",
                    threshold="15",
                    beyond_threshold="-1",
                    asset=info["provenance"]["asset"],
                    seed_cost="0 at source pixel centre",
                )
    finally:
        _state.clear()
    source_audit.update(
        source_pixels_in_output=int(counts[0]),
        usable_source_pixels=int(counts[1]),
        blocked_source_pixels=int(counts[0] - counts[1]),
    )
    log.info("walking sources: %d usable pixels, %d blocked/missing (no snapping)", counts[1], counts[0] - counts[1])
    if counts[1] == 0:
        raise ValueError("no eligible source pixels are traversable; inspect friction/SMOD masks and coordinates")
    return coverage, source_audit


def prepare(where, area, regions):
    paths = where.inputs
    paths = {k: paths[k] for k in ("water", "regions", "hrsl", "smod")}
    paths["friction"] = where.inputs["friction"]
    paths["provenance"] = (
        walking.DOWNLOAD_MANIFEST
        if paths["friction"].name == walking.DOWNLOAD_FILENAME
        else paths["friction"].with_suffix(".json")
    )
    info = walking.inspect(paths["friction"], regions.total_bounds)
    # Code content is part of the key; methodology edits cannot silently reuse earlier results.
    from . import aggregate, population, raster

    code = [Path(m.__file__) for m in (walking, walking_population, aggregate, population, raster)] + [Path(__file__)]
    signatures = input_fingerprints(paths)
    key = digest(*signatures, *(p.read_text() for p in code), repr(config.HEX), str(config.POP_RES), str(config.WINDOW))
    cache = where.cache / "walking" / key
    cache.mkdir(parents=True, exist_ok=True)
    completed = cache / "complete.json"
    if completed.is_file() and all(
        (cache / f).is_file() for f in ("stats.parquet", "coverage.tif", "one_way_minutes.tif")
    ):
        meta = json.loads(completed.read_text())
        return pd.read_parquet(cache / "stats.parquet"), cache / "coverage.tif", meta
    with timed("MAP walking routes"):
        coverage, audit = route(paths, regions, cache, info, config.WORKERS)
    with timed("MAP walking HRSL pixel accounting"):
        stats = walking_population.run(paths["hrsl"], regions, coverage, cache / "population", config.WORKERS)
    validate_stats(stats)
    log.info("walking HRSL: total %.0f, covered %.0f, uncovered %.0f (unclassified %.0f)", *stats.sum().tolist())
    meta = {
        "asset": info["provenance"]["asset"],
        "provenance": info["provenance"],
        "one_way_minutes": walking.THRESHOLD,
        "round_trip_minutes": 30,
        "queue_minutes": None,
        "cache_key": key,
        "halo_pixels": info["halo"],
        "source_audit": audit,
        "input_fingerprints": signatures,
        "totals": stats.sum().to_dict(),
        "water_barrier": "GHS-SMOD 2025 class 10; missing SMOD/friction classified unknown",
        "population_assignment": "HRSL pixel centres; res-9 H3 parent at res-6; existing region rasterization",
    }
    with atomic(cache / "stats.parquet") as tmp:
        stats.to_parquet(tmp)
    with atomic(completed) as tmp:
        tmp.write_text(json.dumps(meta, indent=2, allow_nan=False))
    return stats, coverage, meta


def validate_stats(stats, existing_pop=None):
    a = stats[walking.FIELDS]
    if not np.isfinite(a.to_numpy()).all() or (a.to_numpy() < -1e-6).any():
        raise ValueError("nonfinite or negative walking population")
    np.testing.assert_allclose(a.pop_walk_covered + a.pop_walk_uncovered, a.pop_walk_total, atol=1e-5, rtol=1e-10)
    if (a.pop_walk_unknown > a.pop_walk_uncovered + 1e-5).any():
        raise ValueError("unknown population exceeds uncovered population")
    if existing_pop is not None:
        # The existing res-9 cache stores float32 sums; permit only its rounding error.
        np.testing.assert_allclose(
            a.pop_walk_total,
            existing_pop,
            rtol=2e-6,
            atol=0.05,
            err_msg="walking HRSL denominator differs from existing hex/region population",
        )


def adjust_hybrid(units, fields, paths, regions, cache):
    """Use cached routes; summarize HRSL at Hybrid's own res-9 cell/region resolution."""
    from . import hybrid

    fine_path = cache / "population-res9.parquet"
    if not fine_path.is_file():
        fine = walking_population.run(
            paths["hrsl"],
            regions,
            cache / "coverage.tif",
            cache / "population-res9",
            config.WORKERS,
            res=config.POP_RES,
        )
        with atomic(fine_path) as tmp:
            fine.to_parquet(tmp)
    else:
        fine = pd.read_parquet(fine_path)
    index = pd.MultiIndex.from_frame(units[["cell", "region"]])
    fine = fine.reindex(index)
    if fine.isna().any().any():
        raise ValueError("fine walking population does not cover all Hybrid cells")
    np.testing.assert_allclose(fine.pop_walk_total, units["pop"], rtol=2e-6, atol=0.05)
    fraction = np.divide(
        fine.pop_walk_covered.to_numpy(),
        fine.pop_walk_total.to_numpy(),
        out=np.zeros(len(units)),
        where=fine.pop_walk_total.to_numpy() > 0,
    )
    del fine
    return hybrid.walking_adjusted(fields, fraction)


def validate_cached_inputs(meta, paths):
    """A derived-only rerun cannot attach historical routes to changed source/population inputs."""
    names = ("water", "regions", "hrsl", "smod", "friction")
    if any(name not in paths for name in names):
        raise ValueError("walking cache validation requires water, regions, hrsl, smod and friction paths")
    current = set(input_fingerprints({k: paths[k] for k in names}))
    recorded = {s for s in meta.get("input_fingerprints", []) if s.split(":", 1)[0] in names}
    if current != recorded:
        raise ValueError("walking cache inputs changed or provenance missing; reconcile sources before regeneration")


def regenerate_hybrid(where, area):
    """Only adjusted stats and hex tiles, reusing the published routing cache and base hex geometry."""
    import inspect

    import h3.api.basic_int as h3

    from . import access, aggregate, catalog, downscale, hybrid, jmp, pipeline, tiles

    paths, dest, base_cache = where.inputs, where.out, where.cache
    doc_path = dest / "regions.json"
    original = doc_path.read_bytes()
    doc = json.loads(original)
    meta = doc["meta"]
    route_cache = base_cache / "walking" / meta["walking"]["cache_key"]
    if not (route_cache / "complete.json").is_file():
        raise ValueError("a completed walking cache is required; this command never runs routing")
    validate_cached_inputs(meta["walking"], paths)
    regions = pipeline.read_regions(paths["regions"], area)
    if meta["regions"] != regions.iso.tolist():
        raise ValueError("region order differs from the published bundle")
    key = digest(
        meta["walking"]["cache_key"],
        fingerprint(route_cache / "coverage.tif"),
        *(fingerprint(paths[k]) for k in ("water", "regions", "hrsl", "jmp")),
        *(Path(m.__file__).read_text() for m in (hybrid, downscale)),
        inspect.getsource(pipeline.hybrid_fields),
        inspect.getsource(pipeline.prem_fields),
        Path(config.__file__).read_text(),
        inspect.getsource(adjust_hybrid),
        Path(walking_population.__file__).read_text(),
    )
    work = base_cache / f"walking-hybrid-{key}"
    work.mkdir(exist_ok=True)
    pop_key = digest(*(fingerprint(paths[k]) for k in ("water", "regions", "hrsl")), str(config.POP_RES))
    units = pd.read_parquet(base_cache / f"cells_{pop_key}.parquet")
    components_path = work / "hybrid-components.parquet"
    if components_path.is_file():
        fields = pd.read_parquet(components_path)
    else:
        log.info("Reusing original Hybrid v2 functions to recover res-9 components")
        records = pipeline.read_records(paths["water"], area)
        lon, lat = access.centroids(units.cell.to_numpy())
        country = regions.country.to_numpy()[units.region.to_numpy()]
        pop = units["pop"].to_numpy(float)
        table = jmp.read(paths["jmp"])
        base = pipeline.jmp_fields(pop, country, table)
        z = downscale.density(base_cache / "density_30s.tif", lon, lat)
        prem, _ = pipeline.prem_fields(z, pop, country, base["pop_jmp"], table)
        result, _ = pipeline.hybrid_fields(
            access.xyz(lon, lat), access.xyz(records.lon, records.lat), records, pop, base["pop_jmp"], prem
        )
        fields = pd.DataFrame(
            {"pop_jmp": base["pop_jmp"], **prem, **{k: v for k, v in result.items() if k.startswith("pop_h_off_")}}
        )
        with atomic(components_path) as tmp:
            fields.to_parquet(tmp)
        del records, lon, lat, country, pop, table, base, z, prem, result
    adjusted_path = work / "adjusted-res6.parquet"
    if adjusted_path.is_file():
        t = pd.read_parquet(adjusted_path)
    else:
        # A separately started refinement can finish without being repeated by this command.
        log.info("Restricting mapped-point service at res-9, with unchanged on-premises access")
        extra = adjust_hybrid(units, fields, paths, regions, route_cache)
        for name, values in extra.items():
            fields[name] = values
        del extra
        t = fields.groupby([aggregate.parent(units.cell, 6), units.region.to_numpy()]).sum()
        t.index.names = ["cell", "region"]
        hybrid.validate_walking(t)
        with atomic(adjusted_path) as tmp:
            t.to_parquet(tmp)
    unit_count = len(units)
    del fields, units
    new_fields = [c for c in t if c.startswith("pop_hw_off_")]
    old_fields = [c for c in t if c not in new_fields]
    counts = {"res9_cells": unit_count}
    for level, labels in [("adm1", regions.iso), ("countries", regions.country)]:
        grouped = t.groupby(labels.to_numpy()[t.index.get_level_values("region")]).sum()
        hybrid.validate_walking(grouped)
        counts[level] = len(grouped)
        for iso, row in grouped.iterrows():
            entry = doc[level][iso]
            # The original model must reproduce published components exactly after existing rounding.
            for name in old_fields:
                if int(round(row[name])) != entry.get(name, 0):
                    raise ValueError(f"original Hybrid differs from published {level}/{iso}/{name}")
            for name in new_fields:
                entry[name] = int(round(row[name]))
                if not 0 <= entry[name] <= entry[name.replace("pop_hw_off_", "pop_h_off_")]:
                    raise ValueError(f"rounded adjusted component exceeds original: {level}/{iso}/{name}")
    hybrid.validate_walking(t.sum().to_dict())
    for name in old_fields:
        if int(round(t[name].sum())) != meta["totals"].get(name, 0):
            raise ValueError(f"original Hybrid total differs: {name}")
    for name in new_fields:
        meta["totals"][name] = int(round(t[name].sum()))
    meta["fields"] = list(dict.fromkeys([*meta["fields"], *new_fields]))
    meta["layers"] = catalog.layers(True)
    meta["walking"]["model"] = "hybrid-v2-restricted"
    meta["walking"]["integration"] = "unchanged prem + original off * HRSL-covered fraction per res-9 cell/region"
    meta["walking"]["adjusted_cache"] = work.name
    levels = {}
    for res in config.HEX:
        level = t.groupby(aggregate.parent(t.index.get_level_values("cell"), res)).sum()
        hybrid.validate_walking(level)
        counts[f"hex{res}"] = len(level)
        levels[res] = level.round().astype("int64").to_dict("index")
    # Preserve every original feature, geometry, zoom limit and model field.
    # Add only restricted mapped-point fields; original hex archive stays untouched.
    seq = work / "hex-walking-adjusted.geojsonl"
    with seq.open("w") as out, (base_cache / "hex.geojsonl").open() as source:
        for line in source:
            feat = json.loads(line)
            props = feat["properties"]
            res = props["res"]
            ring = feat["geometry"]["coordinates"][0][:-1]
            lon, lat = np.mean(ring, axis=0)
            cell = h3.latlng_to_cell(float(lat), float(lon), res)
            row = levels[res].get(cell, {})
            for name in old_fields:
                if props.get(name, 0) != row.get(name, 0):
                    raise ValueError(f"original hex component mismatch {res}/{cell}/{name}")
            for name in new_fields:
                if not 0 <= row.get(name, 0) <= props.get(name.replace("pop_hw_off_", "pop_h_off_"), 0):
                    raise ValueError(f"rounded adjusted hex component exceeds original: {res}/{cell}/{name}")
                if row.get(name, 0):
                    props[name] = row[name]
            out.write(json.dumps(feat, separators=(",", ":")) + "\n")
    name = f"hex-walking-hybrid-{key}.pmtiles"
    if not (dest / name).is_file():
        tiles.tippecanoe(
            dest / name,
            [str(seq)],
            "-l",
            "hex",
            "-Z0",
            "-z8",
            "--no-feature-limit",
            "--no-tile-size-limit",
            "--no-tiny-polygon-reduction",
            "--no-simplification-of-shared-nodes",
            "-P",
        )
    meta["hex_tiles"] = name
    report = {
        "verified_units": counts,
        "all_adjusted_le_original": True,
        "original_components_preserved": True,
        "pathfinding_rerun": False,
        "coverage_display_cap": 100,
        "all_rounded_adjusted_components_le_original": True,
        "original_pct": 100 * (t.pop_prem.sum() + t.pop_h_off_main.sum()) / t.pop_jmp.sum(),
        "adjusted_pct": 100 * (t.pop_prem.sum() + t.pop_hw_off_main.sum()) / t.pop_jmp.sum(),
    }
    (work / "validation.json").write_text(json.dumps(report, indent=2))
    backup = dest / f"regions-before-walking-hybrid-{digest(original.hex())}.json"
    if not backup.exists():
        shutil.copy2(doc_path, backup)
    with atomic(doc_path) as tmp:
        tmp.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
    log.info("Published adjusted Hybrid: %s", report)


if __name__ == "__main__":
    import argparse
    import fcntl

    from water_core.config import area as get_area

    from .paths import load

    parser = argparse.ArgumentParser(description="Adjust Hybrid using existing walking routes; never reroute")
    parser.add_argument("--adjust-hybrid", action="store_true", required=True)
    parser.add_argument("--paths", help="input/output YAML; otherwise UI_PATHS or the default paths.yaml")
    parser.add_argument("--area", default="africa", choices=["africa"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ar = get_area(args.area)
    where = load(ar, args.paths)
    with (where.cache / "walking.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        regenerate_hybrid(where, ar)
