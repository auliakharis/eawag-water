"""backend -> classify -> `water_core.dataset.finish` (regions, dedup) -> GeoParquet. Every candidate is kept with its
verdict."""

import json
import logging
import multiprocessing as mp
from pathlib import Path

import geopandas as gpd
import pandas as pd

from water_core import dataset
from water_core.utils import atomic, cpus, timed

from . import regions
from .backends import Batch, get_backend
from .categories import CATEGORIES
from .config import SOURCE, Context
from .rules import Category
from .tags import observed

log = logging.getLogger(__name__)

Errors = list[tuple[str, str]]  # (feature_id, error)

_category: Category | None = None  # set in each worker process


def classify(raw: gpd.GeoDataFrame, category: Category) -> tuple[gpd.GeoDataFrame, Errors]:
    """One row per matched candidate: id, verdict, attributes, observation date, raw tags as JSON.

    Objects the rules fail on are skipped and returned as errors, so one odd object cannot abort a long run.
    """
    ids, raw_tags = [f"{SOURCE}:{i}" for i in raw["feature_id"]], raw["tags"].tolist()
    keep, records, errors = [], [], []
    for i, (fid, tags) in enumerate(zip(ids, raw_tags, strict=True)):
        try:
            record = category.classify(tags)
        except Exception as e:
            errors.append((fid, repr(e)))
            continue
        if record is not None:
            keep.append(i)
            records.append(record)
    out = gpd.GeoDataFrame(
        pd.DataFrame(records, columns=category.columns), geometry=raw.geometry.values[keep], crs=4326
    )
    kept_tags = [raw_tags[i] for i in keep]
    out["source"] = SOURCE
    out["feature_id"] = [ids[i] for i in keep]
    out["observed"] = [observed(t) for t in kept_tags]
    out["raw"] = [json.dumps(t, ensure_ascii=False) for t in kept_tags]
    return out, errors


def _init_worker(category: str) -> None:
    global _category
    logging.basicConfig(level=logging.WARNING)
    _category = CATEGORIES[category]


def _classify_batch(load: Batch) -> tuple[gpd.GeoDataFrame, Errors]:
    return classify(load(), _category)


def classify_all(batches: list[Batch], category: Category) -> tuple[gpd.GeoDataFrame, Errors]:
    """Classify batches in one worker per core; workers find the category by name in the registry."""
    workers = min(cpus(), len(batches))
    if workers > 1 and CATEGORIES.get(category.name) is category:
        with mp.get_context("spawn").Pool(workers, _init_worker, (category.name,)) as pool:
            parts = list(pool.imap(_classify_batch, batches))
    else:
        parts = [classify(load(), category) for load in batches]
    if not parts:
        parts = [classify(gpd.GeoDataFrame({"feature_id": [], "tags": []}, geometry=[], crs=4326), category)]
    frames, errors = zip(*parts, strict=True)
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=4326), [e for es in errors for e in es]


def _write_errors(ctx: Context, category: Category, errors: Errors) -> None:
    path = ctx.outputs(category.name) / "rule_errors.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(errors, columns=["feature_id", "error"]).to_csv(path, index=False)
    log.warning("rules failed on %d objects (skipped, see %s), first: %s", len(errors), path, errors[0])


def run(ctx: Context, category: Category) -> Path:
    reg = regions.load(ctx)  # before the classification, so a failure here costs nothing
    with timed(f"extract + classify {category.name}"):
        out, errors = classify_all(get_backend(ctx).extract(ctx.pbf, category.selectors()), category)
    log.info("%d candidates, %d included", len(out), out.included.sum())
    if errors:
        _write_errors(ctx, category, errors)
    with timed("regions + dedup"):
        out = dataset.finish(out, category.table, reg, category.dedup)
    path = ctx.features(category.name)
    with atomic(path) as tmp:
        out.to_parquet(tmp)
    log.info("%d kept -> %s", out.kept.sum(), path)
    return path
