// Independently decode existing vector PMTiles against full-precision cache samples.
import { readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";
import { PMTiles } from "pmtiles";
import { VectorTile } from "@mapbox/vector-tile";
import Pbf from "pbf";
const bytes = readFileSync("public/data/hex.pmtiles");
const tiles = new PMTiles({getKey: () => "local-hex", getBytes: async (off: number, len: number) => ({data: bytes.buffer.slice(bytes.byteOffset+off,bytes.byteOffset+off+len)})});
const samples = JSON.parse(readFileSync("../ui_pipeline/audits/walking-hex-samples.json", "utf8"));
function contains(ring: number[][], x: number, y: number) {
  let inside = false;
  for (let i=0,j=ring.length-1;i<ring.length;j=i++) {
    const a=ring[i], b=ring[j];
    if ((a[1]>y)!==(b[1]>y) && x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]) inside=!inside;
  }
  return inside;
}
for (const s of samples) {
  const n=2**s.z, x=Math.floor((s.lon+180)/360*n), y=Math.floor((1-Math.asinh(Math.tan(s.lat*Math.PI/180))/Math.PI)/2*n);
  const tile = await tiles.getZxy(s.z,x,y);
  assert.ok(tile);
  const layer = new VectorTile(new Pbf(tile!.data)).layers.hex;
  let match=false;
  for(let i=0;i<layer.length;i++) {
    const f=layer.feature(i), geo=f.toGeoJSON(x,y,s.z);
    if (geo.geometry.type!=='Polygon' || !contains(geo.geometry.coordinates[0],s.lon,s.lat)) continue;
    assert.equal(f.properties.res,s.res);
    assert.equal(f.properties.pop_walk_total ?? 0,s.total);
    assert.equal(f.properties.pop_walk_covered ?? 0,s.covered);
    match=true; break;
  }
  assert.ok(match,`${s.name} res ${s.res}`);
}
writeFileSync("../ui_pipeline/audits/walking-hex-tile-audit.json",JSON.stringify(samples,null,2)+"\n");
console.log(`All ${samples.length} existing hex tile samples match the rounded HRSL cache sums at H3 resolutions 4, 5 and 6.`);
