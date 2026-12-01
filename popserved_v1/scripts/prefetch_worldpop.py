"""Download WorldPop rasters for every JMP country and every country in a point file (resumable).

    .venv/bin/python scripts/prefetch_worldpop.py --resolution 100m --points osm_world_drinking_water.parquet
"""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from popserved import sources  # noqa: E402
from popserved.ingest import jmp, un  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--resolution", default="100m")
ap.add_argument("--year", type=int, default=2024)
ap.add_argument("--points", type=Path)
ap.add_argument("--threads", type=int, default=4)
args = ap.parse_args()

isos = set(jmp.read_estimates(sources.jmp_file("WLD"))["iso3"])
if args.points:
    m49 = un.read_m49()
    iso2 = pd.read_parquet(args.points, columns=["country"])["country"].dropna().unique()
    isos |= set(pd.Series(iso2).map({**dict(zip(m49["iso2"], m49["iso3"])), "XK": "XKX", "TW": "TWN"}).dropna())
t0 = time.time()


def get(iso3):
    try:
        p = sources.worldpop_file(iso3, args.year, resolution=args.resolution)
        return iso3, f"ok {p.stat().st_size / 1e6:.0f} MB"
    except Exception as err:  # noqa: BLE001
        return iso3, f"FAILED {type(err).__name__}: {err}"[:150]


with ThreadPoolExecutor(args.threads) as ex:
    for i, f in enumerate(as_completed([ex.submit(get, c) for c in sorted(isos)]), 1):
        iso3, msg = f.result()
        print(f"[{time.time() - t0:6.0f}s] {i}/{len(isos)} {iso3} {msg}", flush=True)
