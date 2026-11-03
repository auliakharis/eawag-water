// Web worker: loads chunk files on demand (kept) and runs the access model (model.ts) for a selection. A newer
// request makes the running one stop at its next pause.
import { decode, distanceM, model, params, points, total, type Assumptions, type Chunk, type ModelMeta } from "./model";

export interface WorkerMeta extends ModelMeta { availability: string[]; jmp: string[]; sources: string[] }
export interface Request {
  id: number;
  base: string; // data/ URL
  meta: WorkerMeta;
  chunks: string[];
  assumptions: Assumptions;
  scenario: string;
  regions?: number[]; // region rows (meta.regions), or
  circle?: [lng: number, lat: number, km: number]; // also counts the points in it
}
// byRegion (region requests): region row -> [population, served in total]
export interface Reply { id: number; stats?: Record<string, number>; byRegion?: Record<number, [number, number]>; error?: string }

const cache = new Map<string, Promise<Chunk>>();
const KEEP = 300; // chunks kept beyond the current request's
let latest = 0;
const STALE = "stale";

async function fetchChunk(base: string, id: string): Promise<Chunk> {
  const res = await fetch(new URL(`chunks/${id}.bin.gz`, base));
  if (!res.ok) throw new Error(`chunks/${id}: HTTP ${res.status}`);
  let buf = await res.arrayBuffer();
  const head = new Uint8Array(buf, 0, 2);
  if (head[0] === 0x1f && head[1] === 0x8b) // else already decoded by the server (Content-Encoding)
    buf = await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
  return decode(id, buf);
}

// counts of the points in the circle, as ui_pipeline.aggregate.counts
function counts(meta: WorkerMeta, cells: Chunk[], keep: (lat: number, lng: number) => boolean): Record<string, number> {
  const out: Record<string, number> = { n: 0, n_recent: 0 };
  const nAp = meta.ap_classes.length, nf = meta.availability.indexOf("non_functional");
  const add = (f: string) => (out[f] = (out[f] ?? 0) + 1);
  for (const c of cells) {
    for (let j = 0; j < c.m; j++) {
      if (!keep(c.plat[j], c.plng[j])) continue;
      if (c.type[j] < nAp) {
        add("n");
        add(`n_src_${meta.sources[c.src[j]]}`);
        add(`n_av_${meta.availability[c.av[j]]}`);
        if (c.jmp[j] < meta.jmp.length) add(`n_jmp_${meta.jmp[c.jmp[j]]}`);
        if (c.recent[j]) add("n_recent");
      } else {
        add(`n_inf_${meta.types[c.type[j]]}`);
        if (c.av[j] === nf) add(`n_inf_nf_${meta.types[c.type[j]]}`);
      }
    }
  }
  return out;
}

async function run(r: Request): Promise<Omit<Reply, "id">> {
  const pause = () => new Promise<void>((ok, no) => setTimeout(() => (r.id === latest ? ok() : no(new Error(STALE)))));
  const cells: Chunk[] = [];
  const need = new Set(r.chunks);
  for (const id of cache.keys()) if (cache.size > KEEP && !need.has(id)) cache.delete(id); // oldest first
  for (const id of r.chunks) {
    const c = cache.get(id) ?? fetchChunk(r.base, id).catch((e) => { cache.delete(id); throw e; });
    cache.delete(id);
    cache.set(id, c); // most recently used last
    cells.push(await c);
    await pause();
  }
  const p = points(cells, r.scenario, r.meta.availability.indexOf("non_functional"));
  const res = await model(cells, p, params(r.meta, r.assumptions), r.meta.bands, pause);
  let stats: Record<string, number>, byRegion: Reply["byRegion"];
  if (r.circle) {
    const [lng, lat, km] = r.circle;
    const inCircle = (a: number, b: number) => Math.abs(a - lat) * 111000 <= km * 1000 && distanceM(lat, lng, a, b) <= km * 1000;
    stats = { ...total(cells, res, r.meta.bands, (c, k) => inCircle(c.lat[k], c.lng[k])), ...counts(r.meta, cells, inCircle) };
  } else {
    const set = new Set(r.regions);
    stats = total(cells, res, r.meta.bands, (c, k) => set.has(c.region[k]));
    byRegion = {};
    let i = 0;
    for (const c of cells) {
      for (let k = 0; k < c.n; k++, i++) {
        if (!set.has(c.region[k])) continue;
        const v = (byRegion[c.region[k]] ??= [0, 0]);
        v[0] += c.pop[k];
        v[1] += res.served_ap[i] + res.served_inf[i];
      }
    }
  }
  for (const f of Object.keys(stats).filter((f) => /^(within|served|d\d+)_/.test(f))) {
    stats[`pop_${f}_${r.scenario}`] = stats[f];
    delete stats[f];
  }
  return { stats, byRegion };
}

self.onmessage = async (e: MessageEvent<Request>) => {
  const r = e.data;
  latest = r.id;
  let reply: Reply;
  try {
    reply = { id: r.id, ...(await run(r)) };
  } catch (err) {
    reply = { id: r.id, error: err instanceof Error ? err.message : String(err) };
  }
  (self as unknown as Worker).postMessage(reply);
};
