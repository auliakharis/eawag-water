"""QuackOSM backend (DuckDB): the reference geometry builder. Select with --backend quackosm."""

import tempfile
from pathlib import Path

import quackosm as qosm

from water_core.utils import cpus, memory_bytes

from . import ROW_GROUP, ParquetBackend, TagsFilter


class QuackOSM(ParquetBackend):
    name = "quackosm"

    def convert(self, source: Path, tags_filter: TagsFilter, out: Path) -> None:
        with tempfile.TemporaryDirectory(prefix="quackosm-", dir=self.ctx.tmp) as work:
            qosm.convert_pbf_to_parquet(
                source, tags_filter=tags_filter, keep_all_tags=True, explode_tags=False, result_file_path=out,
                row_group_size=ROW_GROUP, sort_result=False, ignore_cache=True, working_directory=work,
                verbosity_mode="silent", cpu_limit=cpus(), memory_limit=memory_bytes(),
            )  # fmt: skip
