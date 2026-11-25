"""Read-only audit of an existing Africa walking cache; independent SciPy graph solver.
Run with the project environment and PYTHONPATH=water_core/src:ui_pipeline/src.
"""
import json
from pathlib import Path
import sys

import geopandas as gpd
import h3.api.basic_int as h3
import numpy as np
import pandas as pd
from pyproj import Geod
import rasterio
from rasterio.features import rasterize
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window, from_bounds
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
import shapely

from water_core.config import Data, area
from ui_pipeline import config, pipeline, walking

root = Path(sys.argv[1] if len(sys.argv) > 1 else 'data')
doc = json.loads((root / 'derived/ui/africa/regions.json').read_text())
cache = root / 'derived/ui/cache/africa/walking' / doc['meta']['walking']['cache_key']
paths = config.inputs(Data(root), area('africa'))
regions = pipeline.read_regions(paths['regions'], area('africa'))
report = {'cache': str(cache), 'routes': [], 'population': []}
geo = Geod(ellps='WGS84')
places = [('Nairobi', 36.82, -1.29), ('Lagos', 3.38, 6.52), ('Cairo', 31.24, 30.04),
          ('Atlantic', 0., 0.), ('Africa edge', 32., 31.5)]
with rasterio.open(walking.input_path(Data(root))) as src, rasterio.open(paths['smod']) as sm, \
     rasterio.open(cache / 'coverage.tif') as cv, rasterio.open(cache / 'one_way_minutes.tif') as tm, \
     WarpedVRT(sm, crs=src.crs, transform=src.transform, width=src.width, height=src.height, nodata=0) as smod:
    # Whole-output consistency, independent of the route solver.
    counts = {0: 0, 1: 0, 255: 0}; max_time = 0.
    for _, win in cv.block_windows(1):
        a, t = cv.read(1, window=win), tm.read(1, window=win)
        assert np.array_equal(a == 1, (t >= 0) & (t <= 15))
        assert np.array_equal(a == 255, t == -9999)
        assert np.all(t[a == 0] == -1)
        for val in counts: counts[val] += int((a == val).sum())
        max_time = max(max_time, float(t.max()))
    report['raster'] = {'counts': counts, 'max_minutes': max_time}
    for name, lon, lat in places:
        rr, cc = src.index(lon, lat)
        win = Window(cc - 32, rr - 32, 64, 64)  # central 32x32 plus existing proven 16-cell halo
        transform = src.window_transform(win)
        raw = src.read(1, window=win, masked=True); smv = smod.read(1, window=win)
        valid = ~np.ma.getmaskarray(raw) & (smv > 0) & (smv != 10)
        f = raw.data.astype(float)
        west, south, east, north = src.window_bounds(win)
        records = pd.read_parquet(paths['water'], filters=[('kept','==',True), ('lon','>=',west), ('lon','<',east), ('lat','>',south), ('lat','<=',north)])
        # Literal eligibility specification, separately from walking.eligible.
        direct = {'drinking_water_point','water_point','water_tap','water_well','spring','other_with_drinking_water'}
        eligible = np.array([bool(r.kept) and r.layer == 'access_point' and
            (r.feature_type in direct or (r.feature_type == 'fountain' and r.potable in {'yes','conditional'})) and
            r.availability not in {'non_functional','conflicting'} and r.potable not in {'no','conflicting'}
            for r in records.itertuples()], dtype=bool)
        assert np.array_equal(eligible, walking.eligible(records))
        points = records[eligible]
        sr, sc = rasterio.transform.rowcol(transform, points.lon, points.lat)
        sr, sc = np.asarray(sr, int), np.asarray(sc, int)
        seeds = np.unique((sr * 64 + sc)[valid[sr, sc]])
        rows, cols = np.indices((64,64)); edges_i=[]; edges_j=[]; costs=[]
        for dr in [-1,0,1]:
            for dc in [-1,0,1]:
                if dr == dc == 0: continue
                r,c = rows.ravel(),cols.ravel(); y,x=r+dr,c+dc
                ok=(y>=0)&(y<64)&(x>=0)&(x<64); r,c,y,x=(v[ok] for v in [r,c,y,x])
                ok=valid[r,c]&valid[y,x]
                if dr and dc: ok &= valid[r,x]&valid[y,c]
                r,c,y,x=(v[ok] for v in [r,c,y,x])
                lon1,lat1=rasterio.transform.xy(transform,r,c); lon2,lat2=rasterio.transform.xy(transform,y,x)
                distance=geo.inv(lon1,lat1,lon2,lat2)[2]
                edges_i.extend(r*64+c); edges_j.extend(y*64+x)
                costs.extend((f[r,c]+f[y,x])/2*np.asarray(distance))
        graph=coo_matrix((costs,(edges_i,edges_j)),shape=(4096,4096)).tocsr()
        dist=(dijkstra(graph,directed=True,indices=seeds,min_only=True,limit=15)
              if len(seeds) else np.full(4096,np.inf)).reshape(64,64)
        xs,ys=rasterio.transform.xy(transform,rows[16:48,16:48].ravel(),cols[16:48,16:48].ravel())
        actual=np.array(list(tm.sample(zip(xs,ys))))[:,0].reshape(32,32)
        expected=dist[16:48,16:48]; reached=np.isfinite(expected)
        assert np.array_equal(actual>=0,reached), name
        err=float(np.max(np.abs(actual[reached]-expected[reached]))) if reached.any() else 0.
        assert err<1e-5
        examples=[{'minutes':float(x),'cached':float(y)} for x,y in zip(expected[reached][::max(1,int(reached.sum())//3)][:3],actual[reached][::max(1,int(reached.sum())//3)][:3])]
        report['routes'].append({'place':name,'cells_checked':1024,'eligible_points':len(points),'seed_pixels':len(seeds),'covered_cells':int(reached.sum()),'max_error_minutes':err,'examples':examples})
        print(name,report['routes'][-1],flush=True)

with rasterio.open(paths['hrsl']) as hr, rasterio.open(cache/'coverage.tif') as cv:
    for name,lon,lat in places[:3]:
        rr,cc=hr.index(lon,lat)
        c,r=cc//3600*3600,rr//3600*3600
        win=Window(c,r,3600,3600); trans=hr.window_transform(win); bounds=hr.window_bounds(win)
        pop=hr.read(1,window=win,masked=True,out_dtype='float32').filled(0)
        hits=regions.sindex.query(shapely.box(*bounds),predicate='intersects')
        reg=rasterize(((shapely.clip_by_rect(regions.geometry.iloc[i],*bounds),int(i)+1) for i in hits),out_shape=pop.shape,transform=trans,dtype='int16')
        yy,xx=np.nonzero(np.isfinite(pop)&(pop>0)&(reg>0)); weights=pop[yy,xx].astype(float)
        xs,ys=trans.c+(xx+.5)*trans.a,trans.f+(yy+.5)*trans.e
        cr,cl=rasterio.transform.rowcol(cv.transform,xs,ys)
        c0,r0=min(cl),min(cr); mask=cv.read(1,window=Window(c0,r0,max(cl)-c0+1,max(cr)-r0+1))[cr-r0,cl-c0]
        cells=np.array([h3.cell_to_parent(h3.latlng_to_cell(float(y),float(x),9),6) for x,y in zip(xs,ys)],dtype='uint64')
        frame=pd.DataFrame({'cell':cells,'region':reg[yy,xx]-1,'pop_walk_total':weights,'pop_walk_covered':weights*(mask==1),'pop_walk_uncovered':weights*(mask!=1),'pop_walk_unknown':weights*(mask==255)}).groupby(['cell','region']).sum()
        cached=pd.read_parquet(cache/'population'/f'{c}_{r}.parquet').sort_index()
        pd.testing.assert_frame_equal(frame.sort_index(),cached,check_dtype=False,atol=1e-6,rtol=1e-10)
        report['population'].append({'place':name,'window':[c,r],'pixels':len(weights),'hex_region_rows':len(frame),'total':float(weights.sum()),'covered':float(weights[mask==1].sum())})
        print('population',report['population'][-1],flush=True)
stats=pd.read_parquet(cache/'stats.parquet')
report['totals']=stats.sum().to_dict()
np.testing.assert_allclose(stats.sum(),list(doc['meta']['walking']['totals'].values()),atol=1e-4)
for level,labels in [('adm1',regions.iso),('countries',regions.country)]:
    sums=stats.groupby(labels.to_numpy()[stats.index.get_level_values('region')]).sum().round()
    for iso,row in sums.iterrows():
        for field in ['pop_walk_total','pop_walk_covered','pop_walk_unknown']:
            assert row[field]==doc[level][iso][field],(level,iso,field)
report['administrative_rollups']='All country/admin total, covered and unknown counts match rounded cache sums'
print(json.dumps(report,indent=2))
Path('ui_pipeline/audits/walking-africa-audit.json').write_text(json.dumps(report,indent=2)+'\n')

samples=[]
for res,z in [(4,5),(5,7),(6,8)]:
    grouped=stats.groupby([h3.cell_to_parent(int(c),res) for c in stats.index.get_level_values('cell')]).sum()
    for name,lon,lat in places[:3]:
        cell=h3.cell_to_parent(h3.latlng_to_cell(lat,lon,9),res)
        y,x=h3.cell_to_latlng(cell); row=grouped.loc[cell]
        samples.append(dict(name=name,z=z,res=res,lon=x,lat=y,total=round(row.pop_walk_total),covered=round(row.pop_walk_covered)))
Path('ui_pipeline/audits/walking-hex-samples.json').write_text(json.dumps(samples,indent=2)+'\n')
