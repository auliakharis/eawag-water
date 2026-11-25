"""Repair only walking display tiles from an existing cache, preserving all prior artifacts.

python -m ui_pipeline.walking_overlay DATA_ROOT
No pathfinding, population pass, model calculations or vector-tile rebuild.
"""
import json
import shutil
import sys
from pathlib import Path

from water_core.config import Data, area
from water_core.utils import atomic, digest
from . import config, pipeline, raster


def repair(root: Path):
    data, ar = Data(root), area('africa')
    dest = config.out(data, ar)
    path = dest / 'regions.json'
    original = path.read_bytes()
    doc = json.loads(original)
    meta = doc['meta']['walking']
    coverage = config.cache(data, ar) / 'walking' / meta['cache_key'] / 'coverage.tif'
    regions = pipeline.read_regions(config.inputs(data, ar)['regions'], ar)
    name = f"walking-{meta['cache_key']}-display-v3.pmtiles"
    target = dest / name
    if not target.exists():
        with atomic(target) as tmp:
            count = raster.write({'walking': coverage}, {'walking': (3,10)}, regions.total_bounds, tmp,
                kind='walking', clip=regions.to_crs(3857).geometry.to_numpy(),
                meta={'name':'Water accessibility (≤30 min round trip)', 'asset':meta['asset'],
                      'attribution':'MAP 2019 © Weiss et al. (CC BY 4.0); GHS-SMOD © JRC',
                      'display':'v3: preserve valid zeros; clip to Africa reporting regions'})
        print(f'{name}: {count} tiles', flush=True)
    # Retain the exact previous document and every previous archive.
    backup = dest / f'regions-before-display-v3-{digest(original.hex())}.json'
    if not backup.exists():
        shutil.copy2(path, backup)
    meta['overlay'] = name
    meta['display'] = 'v3: preserve valid zeros; clip to Africa reporting regions'
    # Compare every numerical value before publishing the new overlay pointer.
    before = json.loads(original)
    assert before['countries'] == doc['countries'] and before['adm1'] == doc['adm1']
    assert before['meta']['totals'] == doc['meta']['totals']
    with atomic(path) as tmp:
        tmp.write_text(json.dumps(doc,separators=(',',':'),ensure_ascii=False,allow_nan=False))
    print(f'Published overlay pointer; previous metadata: {backup}', flush=True)


if __name__ == '__main__':
    repair(Path(sys.argv[1]))
