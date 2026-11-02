"""Backends turn a PBF and selectors into batches of GeoDataFrame[feature_id, tags: dict, geometry (EPSG:4326)].

`extract` returns picklable batch loaders, so batches can be classified in parallel worker processes. Both backends
filter with osmium and write a cached GeoParquet (feature_id, tags MAP, WKB geometry); they differ in how they
build geometries: `pyosmium` (default, libosmium) or `quackosm` (DuckDB, the reference implementation).
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pyarrow as pa
import pyarrow.parquet as pq

from water_core.utils import atomic, digest, fingerprint, stem

from .. import pbf
from ..config import Context
from ..tags import Sel

Batch = Callable[[], gpd.GeoDataFrame]
TagsFilter = dict[str, bool | list[str]]  # key -> any value (True) or one of these values
ROW_GROUP = 100_000  # rows per batch


def _dicts(col: pa.ChunkedArray) -> list[dict]:
    """MAP column -> dicts, via flat key and value lists (much faster than to_pylist)."""
    m = col.combine_chunks()
    if m.offset:  # sliced arrays have offsets that do not start at 0
        return [dict(x or ()) for x in m.to_pylist()]
    k, v, o = m.keys.to_pylist(), m.items.to_pylist(), m.offsets.to_pylist()
    return [dict(zip(k[a:b], v[a:b], strict=True)) for a, b in zip(o, o[1:], strict=False)]


@dataclass(frozen=True)
class RowGroup:
    path: Path
    index: int

    def __call__(self) -> gpd.GeoDataFrame:
        t = pq.ParquetFile(self.path).read_row_group(self.index, columns=["feature_id", "tags", "geometry"])
        return gpd.GeoDataFrame(
            {"feature_id": t["feature_id"].to_pylist(), "tags": _dicts(t["tags"])},
            geometry=gpd.GeoSeries.from_wkb(t["geometry"].to_numpy(zero_copy_only=False), crs=4326),
        )


class ParquetBackend:
    name: str

    def __init__(self, ctx: Context):
        self.ctx = ctx

    def convert(self, source: Path, tags_filter: TagsFilter, out: Path) -> None:
        raise NotImplementedError

    def to_parquet(self, source: Path, tags_filter: TagsFilter) -> Path:
        """GeoParquet of the objects in `source` matching `tags_filter`; cached."""
        key = digest(self.name, fingerprint(source), json.dumps(tags_filter, sort_keys=True))
        out = self.ctx.cache / f"{stem(source)}_{key}.parquet"
        if not out.exists():
            self.ctx.tmp.mkdir(parents=True, exist_ok=True)
            with atomic(out) as tmp:
                self.convert(source, tags_filter, tmp)
        return out

    def extract(self, source: Path, selectors: Sequence[Sel]) -> list[RowGroup]:
        exprs = pbf.merge(selectors)
        filtered = pbf.filtered(source, exprs, self.ctx.cache)
        parquet = self.to_parquet(filtered, {e.key: True if e.values is None else sorted(e.values) for e in exprs})
        return [RowGroup(parquet, i) for i in range(pq.ParquetFile(parquet).num_row_groups)]


def get_backend(ctx: Context) -> ParquetBackend:
    if ctx.backend == "quackosm":
        from .quackosm import QuackOSM  # optional dependency

        return QuackOSM(ctx)
    from .pyosmium import Pyosmium

    return Pyosmium(ctx)
