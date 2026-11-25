"""Decode original/repaired PMTiles PNGs and check ocean transparency and geographic clipping."""
import gzip
import io
import json
import struct
from pathlib import Path
import numpy as np
from PIL import Image
import shapely
from water_core.config import Data, area
from ui_pipeline import config, pipeline, raster
from ui_pipeline.pmtiles import tile_id


def directory(buf):
    it=iter(gzip.decompress(buf))
    def read():
        value=shift=0
        while True:
            c=next(it); value|=(c&127)<<shift
            if c<128: return value
            shift+=7
    n=read(); ids=np.cumsum([read() for _ in range(n)])
    runs=[read() for _ in range(n)]; lengths=[read() for _ in range(n)]; offsets=[]
    for i in range(n):
        off=read(); offsets.append(off-1 if off else offsets[-1]+lengths[i-1])
    return list(zip(ids,offsets,lengths,runs))


class Archive:
    def __init__(self,path):
        self.blob=path.read_bytes(); b=self.blob; h=struct.unpack('<7sB11Q6B4iB2i',b[:127]); self.offset=h[8]
        entries=[]
        for tid,off,n,run in directory(b[h[2]:h[2]+h[3]]):
            entries.extend(directory(b[h[6]+off:h[6]+off+n]) if run==0 else [(tid,off,n,run)])
        self.entries={int(tid):(off,n) for tid,off,n,_ in entries}
    def tile(self,z,x,y):
        entry=self.entries.get(tile_id(z,x,y))
        if entry is None: return None
        off,n=entry
        return np.asarray(Image.open(io.BytesIO(self.blob[self.offset+off:self.offset+off+n])).convert('RGBA'))


root=Path('data'); dest=root/'derived/ui/africa'
old=Archive(dest/'walking-f47c5dcb06.pmtiles')
meta=json.loads((dest/'regions.json').read_text())['meta']['walking']
new=Archive(dest/meta['overlay'])
assert (old.tile(8,128,128)[:,:,3]>0).all()
assert new.tile(8,128,128) is None
regions=pipeline.read_regions(config.inputs(Data(root),area('africa'))['regions'],area('africa'))
land=shapely.union_all(regions.geometry.to_numpy()); shapely.prepare(land)
checked=pixels=0
for z in [3,4,5]:
    for x in range(2**z):
        for y in range(2**z):
            im=new.tile(z,x,y)
            if im is None: continue
            assert set(np.unique(im[:,:,3])) <= {0,90}
            rr,cc=np.nonzero(im[:,:,3]); n=2**z
            lon=(x+(cc+.5)/256)/n*360-180
            lat=np.degrees(np.arctan(np.sinh(np.pi*(1-2*(y+(rr+.5)/256)/n))))
            assert shapely.contains_xy(land,lon,lat).all(),(z,x,y)
            checked+=1; pixels+=len(rr)
# Numerical output tables were not changed when publishing the corrected pointer.
before=json.loads(next(dest.glob('regions-before-display-v2-07350b5d41.json')).read_text())
after=json.loads((dest/'regions.json').read_text())
assert before['countries']==after['countries'] and before['adm1']==after['adm1']
assert before['meta']['totals']==after['meta']['totals']
result={'old_tiles':len(old.entries),'new_tiles':len(new.entries),'ocean_tile_8_128_128':'was solid teal, now absent/transparent',
        'geographic_mask_tiles_checked':checked,'covered_pixel_centres_checked':pixels,'all_inside_reporting_regions':True,
        'all_administrative_statistics_preserved':True}
print(json.dumps(result,indent=2))
Path('ui_pipeline/audits/walking-display-audit.json').write_text(json.dumps(result,indent=2)+'\n')
