"""osmium-tool wrappers: tag filtering and tag counts.

Reading the planet dominates the run time, so `stage` filters it once with every filter the pipeline needs, and
`filtered` derives each filter from the smallest stage that covers it.
"""

import csv
import json
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

from water_core.utils import atomic, cpus, digest, fingerprint, stem

from .tags import Sel

log = logging.getLogger(__name__)


def expression(s: Sel) -> str:
    """osmium tags-filter expression, e.g. nwr/amenity=drinking_water,fountain"""
    return f"{s.types}/{s}"


def covers(a: Sel, b: Sel) -> bool:
    """Whether everything `b` keeps, `a` keeps too."""
    return (
        a.key == b.key
        and set(b.types) <= set(a.types)
        and (a.values is None or (b.values is not None and b.values <= a.values))
    )


def merge(sels: Iterable[Sel]) -> list[Sel]:
    """One selector per (types, key)."""
    out: dict[tuple[str, str], frozenset[str] | None] = {}
    for e in sels:
        k = (e.types, e.key)
        if k not in out:
            out[k] = e.values
        elif out[k] is not None:
            out[k] = None if e.values is None else out[k] | e.values
    return sorted((Sel(key, v, types) for (types, key), v in out.items()), key=expression)


def _to_json(s: Sel) -> dict:
    return {"types": s.types, "key": s.key, "values": None if s.values is None else sorted(s.values)}


def _from_json(d: dict) -> Sel:
    return Sel(d["key"], None if d["values"] is None else frozenset(d["values"]), d["types"])


def executable() -> str | None:
    exe = Path(sys.prefix) / "bin" / "osmium"  # the env's bin/ is not always on PATH
    return str(exe) if exe.exists() else shutil.which("osmium")


def _osmium(*args: str) -> None:
    cmd = [executable() or "osmium", *args, "--overwrite", "--no-progress"]
    log.debug(" ".join(cmd))
    subprocess.run(cmd, check=True, env={**os.environ, "OSMIUM_POOL_THREADS": str(cpus())})


def tags_filter(source: Path, out: Path, exprs: Iterable[Sel]) -> Path:
    """Objects matching any expression, plus the objects they reference (for geometries)."""
    with atomic(out) as tmp:
        _osmium("tags-filter", str(source), *map(expression, exprs), "-o", str(tmp))
    return out


def _meta(pbf: Path) -> Path:
    return pbf.with_name(pbf.name.removesuffix(".osm.pbf") + ".json")


def stage(source: Path, exprs: Iterable[Sel], cache: Path) -> Path:
    """Prefilter `source` once; its expressions are stored next to it."""
    exprs = merge(exprs)
    out = cache / f"{stem(source)}_stage_{digest(fingerprint(source), *map(expression, exprs))}.osm.pbf"
    if not out.exists():
        log.info("prefiltering %s with %d expressions", source.name, len(exprs))
        tags_filter(source, out, exprs)
    if not _meta(out).exists():  # written last: marks the stage as complete
        with atomic(_meta(out)) as tmp:
            tmp.write_text(json.dumps({"source": fingerprint(source), "expressions": [_to_json(e) for e in exprs]}))
    return out


def find_stage(source: Path, exprs: Iterable[Sel], cache: Path) -> Path | None:
    """Smallest stage of this source that covers all `exprs`."""
    exprs, fp, found = list(exprs), fingerprint(source), []
    for meta in cache.glob(f"{stem(source)}_stage_*.json"):
        m = json.loads(meta.read_text())
        staged = [_from_json(e) for e in m["expressions"]]
        pbf = meta.with_name(meta.name.removesuffix(".json") + ".osm.pbf")
        if m["source"] == fp and pbf.exists() and all(any(covers(s, e) for s in staged) for e in exprs):
            found.append(pbf)
    return min(found, key=lambda p: p.stat().st_size, default=None)


def filtered(source: Path, exprs: Iterable[Sel], cache: Path) -> Path:
    """`source` filtered by `exprs` (from a covering stage if there is one); cached."""
    exprs = merge(exprs)
    base = find_stage(source, exprs, cache) or source
    out = cache / f"{stem(source)}_{digest(fingerprint(base), *map(expression, exprs))}.osm.pbf"
    if not out.exists():
        log.info("filtering %s with %d expressions", base.name, len(exprs))
        tags_filter(base, out, exprs)
    return out


def tags_count(source: Path, out: Path, exprs: Iterable[str] = ("*",)) -> pd.DataFrame:
    """Key counts (`*`, `key`) and value counts (`key=*`) in one pass, cached in `out`; value is None for keys."""
    if not out.exists():
        with atomic(out) as tmp:
            _osmium("tags-count", str(source), *exprs, "-o", str(tmp))
    with out.open(newline="", encoding="utf-8") as f:
        rows = [(int(r[0]), r[1], r[2] if len(r) > 2 else None) for r in csv.reader(f, delimiter="\t")]
    return pd.DataFrame(rows, columns=["n", "key", "value"])
