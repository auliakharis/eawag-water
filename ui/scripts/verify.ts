// The browser model (src/model.ts) with the default assumptions on the chunk files vs the pipeline's regions.json:
//   node --experimental-strip-types scripts/verify.ts <data dir> RW,KE,SZ [lng,lat,km]
// Countries: exact (rounding) agreement expected, distance bands (pop_d<m>_*) included. The radius selection is also
// run with 50 km more buffer: equal results show that the chunks of the buffered bbox suffice.
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { buffer, chunksFor, decode, distanceM, model, params, points, total, type Chunk, type ModelMeta } from "../src/model.ts";

const [dir, countries, circle] = process.argv.slice(2);
const doc = JSON.parse(readFileSync(`${dir}/regions.json`, "utf8"));
const meta: ModelMeta & Record<string, any> = doc.meta;
const p = params(meta, meta.assumptions);
const nf = meta.availability.indexOf("non_functional");
const cache = new Map<string, Chunk>();
const load = (id: string) => {
  if (!cache.has(id)) { const b = gunzipSync(readFileSync(`${dir}/chunks/${id}.bin.gz`)); cache.set(id, decode(id, b.buffer.slice(b.byteOffset, b.byteOffset + b.length))); }
  return cache.get(id)!;
};

async function run(bbox: number[], extra: number, keep: (c: Chunk, k: number) => boolean) {
  const entries = chunksFor(meta, bbox, buffer(p, meta.bands) + extra);
  const cells = entries.map(([id]) => load(id));
  const out: Record<string, number> = { chunks: entries.length, mb: entries.reduce((a, c) => a + c[1], 0) / 2 ** 20 };
  for (const s of meta.scenarios) {
    const t = total(cells, await model(cells, points(cells, s, nf), p, meta.bands), meta.bands, keep);
    out.pop = t.pop;
    for (const f of Object.keys(t).filter((f) => /^(within|served|d\d+)_/.test(f))) out[`pop_${f}_${s}`] = t[f];
  }
  return out;
}

let worst = 0;
for (const cc of countries.split(",")) {
  const ids = meta.regions.map((iso: string, i: number) => [iso, i]).filter(([iso]: [string]) => doc.adm1[iso]?.country === cc);
  const set = new Set(ids.map(([, i]: [string, number]) => i));
  const boxes = ids.map(([iso]: [string]) => doc.adm1[iso].bbox);
  const bbox = [0, 1, 2, 3].map((k) => (k < 2 ? Math.min : Math.max)(...boxes.map((b: number[]) => b[k])));
  const t0 = Date.now();
  const got = await run(bbox, 0, (c, k) => set.has(c.region[k]));
  console.log(`${cc}: ${got.chunks} chunks (${got.mb.toFixed(1)} MB), ${Date.now() - t0} ms`);
  for (const f of Object.keys(got).filter((f) => f.startsWith("pop"))) {
    const want = doc.countries[cc][f], diff = got[f] - want;
    worst = Math.max(worst, Math.abs(diff) > 2 ? Math.abs(diff) / Math.max(want, 1) : 0);
    console.log(`  ${f.padEnd(24)} pipeline ${String(want).padStart(11)}  browser ${got[f].toFixed(1).padStart(13)}  diff ${diff.toFixed(2)}`);
  }
}
if (circle) {
  const [lng, lat, km] = circle.split(",").map(Number);
  const d = km / 111.19, dl = d / Math.cos((lat * Math.PI) / 180);
  const keep = (c: Chunk, k: number) => distanceM(lat, lng, c.lat[k], c.lng[k]) <= km * 1000;
  const a = await run([lng - dl, lat - d, lng + dl, lat + d], 0, keep), b = await run([lng - dl, lat - d, lng + dl, lat + d], 50000, keep);
  console.log(`radius ${km} km at ${lat}, ${lng}: ${a.chunks} chunks vs ${b.chunks} with 50 km more buffer`);
  for (const f of Object.keys(a).filter((f) => f.startsWith("pop"))) {
    console.log(`  ${f.padEnd(24)} ${a[f].toFixed(2).padStart(13)}  ${b[f].toFixed(2).padStart(13)}`);
    if (a[f] !== b[f]) worst = Math.max(worst, 1);
  }
}
console.log(worst < 1e-3 ? "OK: agreement within rounding" : `MISMATCH: worst relative difference ${worst}`);
process.exit(worst < 1e-3 ? 0 : 1);
