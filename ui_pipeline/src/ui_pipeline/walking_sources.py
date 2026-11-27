"""Read-only comparison of eligible routing seeds before rebuilding walking outputs.

Usage: python -m ui_pipeline.walking_sources --old OLD --new NEW --paths PATHS
       --baseline-cache OLD_WALKING_CACHE
No pathfinding, data rewriting or cache adoption is performed.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

from . import walking
from .walking_pipeline import input_fingerprints


def source_pixels(path, friction, smod, info):
    """Use the exact native route extent, eligibility and traversability rules."""
    with rasterio.open(friction) as src:
        core = Window(*info["core"])
        domain = walking.expand(core, info["halo"], src.width, src.height)
        search = walking.expand(domain, info["halo"], src.width, src.height)
        west, south, east, north = src.window_bounds(search)
        columns = ["feature_id", "kept", "layer", "feature_type", "availability", "potable", "lon", "lat"]
        records = pd.read_parquet(path, columns=columns, filters=[("kept", "==", True),
            ("lon", ">=", west), ("lon", "<=", east), ("lat", ">=", south), ("lat", "<=", north)])
        eligible = records[walking.eligible(records)]
        rr, cc = rasterio.transform.rowcol(src.transform, eligible.lon.to_numpy(), eligible.lat.to_numpy())
        seeds = np.unique(np.column_stack([rr, cc]).astype(np.int32), axis=0)
        inside = ((seeds[:, 0] >= 0) & (seeds[:, 0] < src.height) &
                  (seeds[:, 1] >= 0) & (seeds[:, 1] < src.width))
        seeds = seeds[inside]
        x, y = rasterio.transform.xy(src.transform, seeds[:, 0], seeds[:, 1])
        coords = list(zip(x, y))
        costs = np.ma.array([a[0] for a in src.sample(coords, masked=True)]) if coords else np.ma.array([])
        walking.validate_values(costs)
        with rasterio.open(smod) as water, WarpedVRT(water, crs=src.crs, transform=src.transform,
                width=src.width, height=src.height, resampling=Resampling.nearest, nodata=0) as mask:
            classes = np.array([a[0] for a in mask.sample(coords)])
        usable = (~np.ma.getmaskarray(costs) & np.isfinite(costs.filled(np.nan)) &
                  (costs.filled(0) > 0) & (classes > 0) & (classes != 10))
        pixels = set(map(tuple, seeds[usable].tolist()))
    ids = set(eligible.feature_id)
    return ids, pixels, {"eligible_records": len(eligible), "native_source_pixels": len(seeds),
        "usable_source_pixels": len(pixels), "feature_types": eligible.feature_type.value_counts().to_dict()}


def compare(old, new, paths, info, baseline):
    names = ("water", "regions", "friction", "smod")
    environment = {k: paths[k] for k in names}; environment["water"] = old
    signatures = set(input_fingerprints(environment))
    recorded = {s for s in baseline.get("input_fingerprints", []) if s.split(":", 1)[0] in names}
    unchanged = signatures == recorded
    a, ap, ar = source_pixels(old, paths["friction"], paths["smod"], info)
    b, bp, br = source_pixels(new, paths["friction"], paths["smod"], info)
    checksum = lambda pixels: hashlib.sha256(np.asarray(sorted(pixels), dtype="<i4").tobytes()).hexdigest()
    return {"old": ar, "new": br, "added_eligible_ids": len(b-a), "removed_eligible_ids": len(a-b),
            "added_usable_pixels": len(bp-ap), "removed_usable_pixels": len(ap-bp),
            "old_pixel_sha256": checksum(ap), "new_pixel_sha256": checksum(bp),
            "baseline_inputs_unchanged": unchanged, "rerouting_required": not unchanged or ap != bp,
            "method_note": "Reuse additionally requires the same routing algorithm, threshold and barriers. "
                           "This report never authorizes reuse of Hybrid or merged statistics."}


def main():
    from .paths import load
    from .pipeline import read_regions
    from water_core.config import area
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--paths")
    parser.add_argument("--baseline-cache", type=Path, required=True)
    args = parser.parse_args()
    where = load(area("africa"), args.paths)
    regions = read_regions(where.inputs["regions"], area("africa"))
    info = walking.inspect(where.inputs["friction"], regions.total_bounds)
    baseline = json.loads((args.baseline_cache / "complete.json").read_text())
    print(json.dumps(compare(args.old, args.new, where.inputs, info, baseline), indent=2))


if __name__ == "__main__":
    main()
