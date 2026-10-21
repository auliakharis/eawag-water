"""Helpers shared by all pipelines: timing, crash-safe writes, cache keys and resource limits."""

import hashlib
import logging
import os
import resource
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("water_core")


def peak_rss_gb() -> float:
    """Peak resident memory of this process and its finished children."""
    own, children = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return max(own.ru_maxrss, children.ru_maxrss) / 2**20  # KiB on Linux


@contextmanager
def timed(step: str) -> Iterator[None]:
    log.info("%s ...", step)
    start = time.perf_counter()
    yield
    log.info("%s done in %.0fs (peak RSS %.1f GB)", step, time.perf_counter() - start, peak_rss_gb())


@contextmanager
def atomic(path: Path) -> Iterator[Path]:
    """Write to a temporary file and move it to `path` on success, so a killed job leaves no partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}")  # same suffixes, so tools infer the format
    tmp.unlink(missing_ok=True)
    try:
        yield tmp
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def fingerprint(path: Path) -> str:
    st = path.stat()
    return f"{path.name}:{st.st_size}:{st.st_mtime_ns}"


def digest(*parts: str) -> str:
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:10]


def stem(path: Path) -> str:
    """planet-261012.osm.pbf -> planet-261012"""
    return path.name.split(".")[0]


def cpus() -> int:
    """Cores this process may use (under SLURM, fewer than the node has)."""
    return len(os.sched_getaffinity(0))


def memory_bytes(share: float = 0.75) -> int | None:
    """A share of the SLURM memory allocation, or None outside SLURM."""
    mb = os.environ.get("SLURM_MEM_PER_NODE")
    return int(int(mb) * 2**20 * share) if mb else None
