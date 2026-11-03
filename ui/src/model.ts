// Access model, mirror of ui_pipeline/access.py (keep both identical), on the chunk files (chunks/<id>.bin.gz) of
// population cells (H3 res-9 centroids) and modelled points. Stage 1: each cell draws on its nearest eligible access
// point p within radius(p); a point serves at most its capacity, shared among its cells in proportion to their
// population. Stage 2: the cell's unserved rest draws the same way on its nearest enabled infrastructure facility.
// Also the distance band of each stage's nearest point.
// No DOM: runs in the worker and in Node (scripts/verify.ts).
import { cellToLatLng, h3IndexToSplitLong } from "h3-js";

const R = 6371008.8; // water_core.dedup.EARTH_M
const RAD = Math.PI / 180;

export interface Assumption { radius: number; cap: number; on: boolean }
export type Assumptions = Record<string, Assumption>;
export type ChunkEntry = [id: string, bytes: number, w: number, s: number, e: number, n: number];
export interface ModelMeta {
  types: string[]; // type code -> name
  ap_classes: string[];
  as_class: Record<string, string>;
  assumptions: Assumptions; // defaults
  bands: number[]; // m, distance bands
  chunks: ChunkEntry[];
}

export interface Chunk {
  n: number; // cells
  lat: Float64Array; lng: Float64Array; pop: Float32Array; region: Uint16Array;
  m: number; // points
  plat: Float64Array; plng: Float64Array; type: Uint8Array; av: Uint8Array; src: Uint8Array; jmp: Uint8Array; recent: Uint8Array;
}

// uint32 n, m | m float64 lon | m float64 lat | n uint32 key deltas | n float32 pop | n uint16 region | m uint8 each of
// type, av, src, jmp, recent. Key: digits 4-9 of the res-9 cell in its res-3 parent `id` (ui_pipeline.pipeline.keys).
export function decode(id: string, buf: ArrayBuffer): Chunk {
  const [n, m] = new Uint32Array(buf, 0, 2);
  let o = 8;
  const take = <T>(make: (o: number) => T, bytes: number): T => { const a = make(o); o += bytes; return a; };
  const plng = take((o) => new Float64Array(buf, o, m), 8 * m);
  const plat = take((o) => new Float64Array(buf, o, m), 8 * m);
  const keys = take((o) => new Uint32Array(buf, o, n), 4 * n);
  const pop = take((o) => new Float32Array(buf, o, n), 4 * n);
  const region = take((o) => new Uint16Array(buf, o, n), 2 * n);
  const [type, av, src, jmp, recent] = [0, 1, 2, 3, 4].map((k) => new Uint8Array(buf, o + k * m, m));
  const [plo, phi] = h3IndexToSplitLong(id);
  const lat = new Float64Array(n), lng = new Float64Array(n);
  for (let i = 0, key = 0; i < n; i++) {
    key += keys[i];
    const lo = ((plo & 0x3ffff) | ((key & 0x3fff) << 18)) >>> 0; // bits 18-31: digits 5-9 (and digit 4's low bit)
    const hi = ((phi & 0xff0ffff0) | (9 << 20) | (key >>> 14)) >>> 0; // resolution 9, bits 32-35
    [lat[i], lng[i]] = cellToLatLng([lo, hi]);
  }
  return { n, lat, lng, pop, region, m, plat, plng, type, av, src, jmp, recent };
}

export interface Params { radius: Float64Array; cap: Float64Array; on: Uint8Array; inf: Uint8Array } // per type code

export function params(meta: ModelMeta, a: Assumptions): Params {
  const cls = meta.types.map((t) => meta.as_class[t] ?? t);
  return {
    radius: Float64Array.from(cls, (c) => a[c].radius),
    cap: Float64Array.from(cls, (c) => a[c].cap),
    on: Uint8Array.from(cls, (c) => +a[c].on),
    inf: Uint8Array.from(cls, (c) => +!meta.ap_classes.includes(c)),
  };
}

// metres around a selection whose chunks give its exact result: its cells' facilities lie within Rmax, their other
// cells within 2 Rinf; the access points of those within 2 Rap more, and every one of them needs its points (Rmax);
// at least the last distance band; plus 1 km as cell centroids may lie outside a region's bbox
export function buffer(p: Params, bands: number[]): number {
  let ap = 0, inf = 0;
  p.radius.forEach((r, t) => { if (p.on[t]) p.inf[t] ? (inf = Math.max(inf, r)) : (ap = Math.max(ap, r)); });
  return Math.max(2 * (ap + inf) + Math.max(ap, inf), bands[bands.length - 1]) + 1000;
}

export function chunksFor(meta: ModelMeta, [w, s, e, n]: number[], bufferM: number): ChunkEntry[] {
  const dLat = (bufferM / (R * RAD)) * 1.01;
  const dLng = dLat / Math.cos(Math.min(89, Math.max(Math.abs(s - dLat), Math.abs(n + dLat))) * RAD);
  return meta.chunks.filter((c) => c[2] <= e + dLng && c[4] >= w - dLng && c[3] <= n + dLat && c[5] >= s - dLat);
}

export interface Points { m: number; lat: Float64Array; lng: Float64Array; x: Float64Array; y: Float64Array; z: Float64Array; type: Uint8Array; ok: Uint8Array }

// the points of the chunks, ok: eligible in the scenario (excl_nf: availability is not non_functional)
export function points(chunks: Chunk[], scenario: string, nonFunctional: number): Points {
  const m = chunks.reduce((a, c) => a + c.m, 0);
  const p: Points = { m, lat: new Float64Array(m), lng: new Float64Array(m), x: new Float64Array(m), y: new Float64Array(m), z: new Float64Array(m), type: new Uint8Array(m), ok: new Uint8Array(m) };
  let j = 0;
  for (const c of chunks) {
    for (let i = 0; i < c.m; i++, j++) {
      p.lat[j] = c.plat[i]; p.lng[j] = c.plng[i]; p.type[j] = c.type[i];
      p.ok[j] = +(scenario === "all" || c.av[i] !== nonFunctional);
      [p.x[j], p.y[j], p.z[j]] = xyz(c.plng[i], c.plat[i]);
    }
  }
  return p;
}

function xyz(lng: number, lat: number): [number, number, number] {
  const lo = lng * RAD, la = lat * RAD;
  return [R * (Math.cos(la) * Math.cos(lo)), R * (Math.cos(la) * Math.sin(lo)), R * Math.sin(la)];
}

const chord = (d: number) => 2 * R * Math.sin(d / (2 * R));

// the usable points in buckets of `reach` metres (g: degrees of latitude)
interface Grid { g: number; idx: number[]; keys: Float64Array; start: Map<number, number> }
function grid(p: Points, use: Uint8Array, reach: number): Grid {
  const g = (reach / (R * RAD)) * 1.001;
  const idx = [...Array(p.m).keys()].filter((j) => use[j]);
  const keys = new Float64Array(p.m);
  for (const j of idx) keys[j] = Math.floor((p.lat[j] + 90) / g) * 4194304 + Math.floor((p.lng[j] + 180) / g);
  idx.sort((a, b) => keys[a] - keys[b] || a - b);
  const start = new Map<number, number>();
  idx.forEach((j, k) => { if (!start.has(keys[j])) start.set(keys[j], k); });
  return { g, idx, keys, start };
}

// visit(point, chord distance) for the points of the buckets within reach of the cell, until it returns true
function around({ g, idx, keys, start }: Grid, p: Points, lat: number, lng: number, [x, y, z]: number[], visit: (q: number, d: number) => boolean) {
  const dLng = g / Math.cos(Math.min(89.9, Math.abs(lat) + g) * RAD);
  const ix0 = Math.floor((lng - dLng + 180) / g), ix1 = Math.floor((lng + dLng + 180) / g);
  for (let iy = Math.floor((lat - g + 90) / g), iy1 = Math.floor((lat + g + 90) / g); iy <= iy1; iy++) {
    for (let ix = ix0; ix <= ix1; ix++) {
      const kk = iy * 4194304 + ix;
      let s = start.get(kk);
      if (s === undefined) continue;
      for (; s < idx.length && keys[idx[s]] === kk; s++) {
        const q = idx[s];
        if (visit(q, Math.sqrt((x - p.x[q]) ** 2 + (y - p.y[q]) ** 2 + (z - p.z[q]) ** 2))) return;
      }
    }
  }
}

// per cell (in chunk order), the nearest usable point p at great-circle distance <= radius[type[p]]: index, -1 if
// none; ties go to the lower type code. Grid of buckets of the largest radius.
async function nearest(cells: Chunk[], p: Points, use: Uint8Array, radius: Float64Array, pause: () => Promise<void>): Promise<Int32Array> {
  const out = new Int32Array(cells.reduce((a, c) => a + c.n, 0)).fill(-1);
  const r = Float64Array.from(radius, chord);
  let rmax = 0;
  for (let j = 0; j < p.m; j++) if (use[j]) rmax = Math.max(rmax, radius[p.type[j]]);
  if (rmax <= 0) return out;
  const G = grid(p, use, rmax);
  let i = 0, best = -1, bd = Infinity;
  const visit = (q: number, d: number) => {
    const t = p.type[q];
    if (d <= r[t] && (d < bd || (d === bd && t < p.type[best]))) { best = q; bd = d; }
    return false;
  };
  for (const c of cells) {
    for (let k = 0; k < c.n; k++, i++) {
      if ((i & 0x3ffff) === 0) await pause();
      best = -1; bd = Infinity;
      around(G, p, c.lat[k], c.lng[k], xyz(c.lng[k], c.lat[k]), visit);
      out[i] = best;
    }
  }
  return out;
}

// population served of each cell: cells drawing on one point (index, -1: none) share min(capacity, their population)
// in proportion to their population
function served(pop: Float64Array, point: Int32Array, cap: Float64Array): Float64Array {
  const demand = new Float64Array(cap.length);
  for (let i = 0; i < pop.length; i++) if (point[i] >= 0) demand[point[i]] += pop[i];
  const ratio = demand.map((d, j) => (d > 0 ? Math.min(cap[j], d) / d : 0));
  return pop.map((v, i) => (point[i] >= 0 ? v * ratio[point[i]] : 0));
}

// per cell, the distance band of its nearest usable point whatever the points' radius: the first i with distance <=
// bands[i], bands.length if none (as ui_pipeline.access.band). Binary search over the bands, a grid per band.
async function band(cells: Chunk[], p: Points, use: Uint8Array, bands: number[], pause: () => Promise<void>): Promise<Uint8Array> {
  const out = new Uint8Array(cells.reduce((a, c) => a + c.n, 0));
  const grids = bands.map((b) => grid(p, use, b)), r = bands.map(chord);
  let i = 0, hit = false, rb = 0;
  const visit = (_: number, d: number) => (hit = d <= rb);
  for (const c of cells) {
    for (let k = 0; k < c.n; k++, i++) {
      if ((i & 0x3ffff) === 0) await pause();
      const at = xyz(c.lng[k], c.lat[k]);
      let lo = 0, hi = bands.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        hit = false; rb = r[mid];
        around(grids[mid], p, c.lat[k], c.lng[k], at, visit);
        if (hit) hi = mid; else lo = mid + 1;
      }
      out[i] = lo;
    }
  }
  return out;
}

export type Result = Record<"within_ap" | "served_ap" | "within_inf" | "served_inf", Float64Array> & Record<"band_ap" | "band_inf", Uint8Array>;

// per cell (in chunk order): within_ap, served_ap (population), within_inf, served_inf (of the rest); band_ap,
// band_inf: distance band of the nearest eligible access point / enabled facility (band)
export async function model(cells: Chunk[], p: Points, a: Params, bands: number[], pause: () => Promise<void> = async () => {}): Promise<Result> {
  let rest = new Float64Array(cells.reduce((acc, c) => acc + c.n, 0));
  let i = 0;
  for (const c of cells) for (let k = 0; k < c.n; k++) rest[i++] = c.pop[k];
  const cap = Float64Array.from(p.type, (t) => a.cap[t]);
  const out = {} as Result;
  for (const [stage, name] of [[0, "ap"], [1, "inf"]] as const) {
    const use = p.ok.map((ok, j) => +(ok && a.on[p.type[j]] && a.inf[p.type[j]] === stage));
    out[`band_${name}`] = await band(cells, p, use, bands, pause);
    const near = await nearest(cells, p, use, a.radius, pause);
    const within = rest.map((v, i) => (near[i] >= 0 ? v : 0));
    const srv = served(rest, near, cap);
    out[`within_${name}`] = within;
    out[`served_${name}`] = srv;
    rest = rest.map((v, i) => v - srv[i]);
  }
  return out;
}

export function distanceM(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const a = Math.sin(((lat2 - lat1) * RAD) / 2) ** 2 + Math.cos(lat1 * RAD) * Math.cos(lat2 * RAD) * Math.sin(((lng2 - lng1) * RAD) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

// sums of the model over the cells kept by `keep` (chunk, index in it); d<band>_<ap|inf>: population whose nearest
// point lies in that band (above the previous one)
export function total(cells: Chunk[], res: Result, bands: number[], keep: (c: Chunk, k: number) => boolean): Record<string, number> {
  const out: Record<string, number> = { pop: 0, within_ap: 0, served_ap: 0, within_inf: 0, served_inf: 0, cells: 0 };
  for (const b of bands) out[`d${b}_ap`] = out[`d${b}_inf`] = 0;
  let i = 0;
  for (const c of cells) {
    for (let k = 0; k < c.n; k++, i++) {
      if (!keep(c, k)) continue;
      out.cells++;
      out.pop += c.pop[k];
      for (const f of ["within_ap", "served_ap", "within_inf", "served_inf"] as const) out[f] += res[f][i];
      for (const s of ["ap", "inf"] as const) if (res[`band_${s}`][i] < bands.length) out[`d${bands[res[`band_${s}`][i]]}_${s}`] += c.pop[k];
    }
  }
  return out;
}
