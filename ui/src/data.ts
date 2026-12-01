// The precomputed files under data/ (ui_pipeline): regions.json, and the chunk files the worker reads to recompute
// a selection (worker.ts, model.ts).
import type { Layer } from "./catalog";
import { buffer, chunksFor, params, type Assumptions } from "./model";
import type { Reply, Request, WorkerMeta } from "./worker";

export type Stats = Record<string, number>;

export interface Meta extends WorkerMeta {
  area: string;
  generated: string;
  fields: string[];
  scenarios: string[];
  recent_since: string;
  pop_res: number;
  population_ramp: [number, string][];
  bounds: [number, number, number, number];
  totals: Stats;
  regions: string[]; // adm1 ids by region row (chunk files)
  layers: Layer[]; // the layer catalogue (ui_pipeline/catalog.py)
  hybrid: {
    reach_m: Record<string, number>; capacity: Record<string, number>; rounds: number; shrink: number; walk: Record<string, Record<string, number>>;
    downscaling: { b: number; b_lo: number; b_hi: number; rmse_pp: number; rmse_flat_pp: number; tolerance: number; by_density: [number | null, number | null][] };
  };
  uncertainty?: {
    draws: number; seed: number; walk: Record<string, [number, number, number]>; reach_m: [number, number];
    capacity: [number, number]; b: [number, number]; min_overlap: number; max_missing: number;
    completeness: Record<string, { mapped: number; pair: [string, string] | null; n_a: number; n_b: number; m: number; missing: number | null; raw?: number | null; method: "chapman" | "pooled" }>;
  };
  jmp_source: { file: string; total_only: string[]; missing: string[]; countries: Record<string, { year: number; pop_t: number; prop_u: number }> };
}

export interface RegionInfo {
  name: string;
  bbox: [number, number, number, number];
  country?: string;
  area_km2: number;
}
export type RegionEntry = RegionInfo & Stats;

export interface Regions {
  meta: Meta;
  countries: Record<string, RegionEntry>;
  adm1: Record<string, RegionEntry>;
}

// largest download (compressed chunks) a selection may need to be recomputed live: ~1 s per MB (distance bands
// included; Nigeria, 5.4 MB: 6.8 s in Node) and ~0.5 GB in the worker (africa: 43.5 MB in all, the largest country 6 MB)
export const LIVE_MB = 15;

export const dataUrl = (path: string) => new URL(`data/${path}`, document.baseURI).href;

export async function loadRegions(): Promise<Regions> {
  const res = await fetch(dataUrl("regions.json"));
  if (!res.ok) throw new Error(`data/regions.json: HTTP ${res.status}`);
  return res.json();
}

export function sum(entries: Stats[], fields: string[]): Stats {
  const out: Stats = Object.fromEntries(fields.map((f) => [f, 0]));
  for (const e of entries) for (const f of fields) out[f] += e[f] ?? 0;
  return out;
}

// the chunks a selection's bbox needs under the assumptions, and their size in MB
export function plan(meta: Meta, bbox: number[], a: Assumptions): { chunks: string[]; mb: number } {
  const entries = chunksFor(meta, bbox, buffer(params(meta, a), meta.bands));
  return { chunks: entries.map((c) => c[0]), mb: entries.reduce((s, c) => s + c[1], 0) / 2 ** 20 };
}

const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
const pending = new Map<number, (r: Reply) => void>();
let seq = 0;
worker.onmessage = (e: MessageEvent<Reply>) => {
  pending.get(e.data.id)?.(e.data);
  pending.delete(e.data.id);
};

// the model's stats for the selection, computed in the worker (a newer call makes older ones resolve with an error)
export function compute(req: Omit<Request, "id" | "base">): Promise<Reply> {
  const id = ++seq;
  worker.postMessage({ ...req, id, base: dataUrl("") });
  return new Promise((resolve) => pending.set(id, resolve));
}
