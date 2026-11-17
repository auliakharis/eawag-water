"""Minimal PMTiles v3 writer for raster tiles (github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md): tiles added in
tile id order, gzip-compressed directories, leaf directories when the root does not fit."""

import gzip
import json
import shutil
import struct
import tempfile
from pathlib import Path

HEADER = 127
ROOT_MAX = 16384 - HEADER
LEAF = 4096  # entries per leaf directory
PNG = 2


def tile_id(z: int, x: int, y: int) -> int:
    """Hilbert index of the tile, after every tile of the lower zooms."""
    n, d, s = 1 << z, 0, 1 << z >> 1
    while s:
        rx, ry = int(x & s > 0), int(y & s > 0)
        d += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx:
                x, y = n - 1 - x, n - 1 - y
            x, y = y, x
        s >>= 1
    return (4**z - 1) // 3 + d


def _varint(v: int, out: bytearray) -> None:
    while v >= 0x80:
        out.append(v & 0x7F | 0x80)
        v >>= 7
    out.append(v)


def directory(entries: list[tuple[int, int, int, int]]) -> bytes:
    """Entries (tile_id, offset, length, run_length; run_length 0: a leaf directory), gzip-compressed."""
    out = bytearray()
    _varint(len(entries), out)
    last = 0
    for tid, *_ in entries:
        _varint(tid - last, out)
        last = tid
    for col in (3, 2):
        for e in entries:
            _varint(e[col], out)
    end = None
    for _, off, length, _ in entries:
        _varint(0 if off == end else off + 1, out)
        end = off + length
    return gzip.compress(bytes(out), mtime=0)


class Writer:
    def __init__(self, path: Path):
        self.path, self.entries = path, []
        self.data = tempfile.TemporaryFile(dir=path.parent)
        self.size = 0

    def add(self, z: int, x: int, y: int, tile: bytes) -> None:
        tid = tile_id(z, x, y)
        if self.entries and tid <= self.entries[-1][0]:
            raise ValueError("tiles must be added in tile id order")
        self.entries.append((tid, self.size, len(tile), 1))
        self.data.write(tile)
        self.size += len(tile)

    def close(self, bounds, minzoom: int, maxzoom: int, metadata: dict) -> None:
        e = self.entries
        root, leaves = directory(e), b""
        if len(root) > ROOT_MAX:
            chunks = [e[i : i + LEAF] for i in range(0, len(e), LEAF)]
            dirs = [directory(c) for c in chunks]
            offsets = [sum(map(len, dirs[:k])) for k in range(len(dirs))]
            root = directory([(c[0][0], o, len(d), 0) for c, o, d in zip(chunks, offsets, dirs, strict=True)])
            leaves = b"".join(dirs)
        meta = gzip.compress(json.dumps(metadata).encode(), mtime=0)
        m_off = HEADER + len(root)
        l_off = m_off + len(meta)
        d_off = l_off + len(leaves)
        e7 = [round(v * 1e7) for v in bounds]
        header = struct.pack(
            "<7sB11Q6B4iB2i", b"PMTiles", 3, HEADER, len(root), m_off, len(meta), l_off, len(leaves), d_off,
            self.size, len(e), len(e), len(e), 1, 2, 1, PNG, minzoom, maxzoom, *e7, minzoom,
            (e7[0] + e7[2]) // 2, (e7[1] + e7[3]) // 2)  # fmt: skip
        assert len(header) == HEADER
        with open(self.path, "wb") as f:
            f.write(header + root + meta + leaves)
            self.data.seek(0)
            shutil.copyfileobj(self.data, f)
        self.data.close()
