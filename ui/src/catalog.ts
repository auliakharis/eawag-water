// The layer catalogue (meta.layers, written by ui_pipeline/catalog.py). Two kinds: data (one dataset as published, at
// its native resolution or summed into coarser units) and model (our estimates, combining datasets). A metric is a
// ratio of additive fields of the stats, so a hexagon, region or selection gives the population-weighted value of its
// cells: value = scale x sum(num) / sum(den); a term "-f" subtracts f; "{s}" is the layer's scenario. `levels`: where
// it is defined. A categorical metric (native raster only) has `categories` instead.
import type { ExpressionSpecification } from "maplibre-gl";

export type Level = "native" | "hex" | "adm1" | "countries";
export interface Metric {
  id: string; label: string; levels: Level[]; note?: string;
  num: string[]; den: string[]; scale: number; unit: string; stops: number[]; ramp: "seq" | "div";
  max?: number; // display cap (rounded counts)
  categories?: [label: string, color: string][];
  range?: { lo: string[]; hi: string[] }; // numerators at the ends of an uncertainty range (same den)
}
export interface Part { label: string; terms: string[]; color: string; levels: Level[] }
export interface Layer {
  id: string; kind: "data" | "model"; label: string; level: Level; description: string; metrics: Metric[];
  source?: string; resolution?: string; inputs?: string[]; native?: { tiles: string; label: string };
  scenarios?: Record<string, string>; compare?: string; compare_fine?: string; live?: boolean; ladder?: Part[];
  ladder_title?: string; // heading of the ladder bar, else by service level
}

export const RAMPS = {
  seq: ["#f7fcf0", "#ccebc5", "#7bccc4", "#43a2ca", "#0868ac", "#084081"],
  div: ["#b2182b", "#ef8a62", "#fddbc7", "#f7f7f7", "#d1e5f0", "#67a9cf", "#2166ac"],
};
export const LEVELS: Record<Level, string> = { native: "Native", hex: "Hexagons", adm1: "Admin 1", countries: "Countries" };
export const KINDS = { model: "Models", data: "Data" } as const;
const NONE = -1e9; // no value (no population, no area)

export type Getter = (field: string) => number;
const field = (term: string, s: string) => term.replace(/^-/, "").replace("{s}", s);
const sign = (term: string) => (term.startsWith("-") ? -1 : 1);

export const sum = (terms: string[], s: string, get: Getter) => terms.reduce((a, t) => a + sign(t) * get(field(t, s)), 0);
export const fieldsOf = (terms: string[], s: string) => terms.map((t) => field(t, s));

export const numeric = (m: Metric) => !m.categories;
export const allowed = (m: Metric, level: Level) => m.levels.includes(level);

export function value(m: Metric, s: string, get: Getter): number {
  if (!numeric(m)) return NaN;
  const den = sum(m.den, s, get);
  return den > 0 ? Math.min(m.max ?? Infinity, (m.scale * sum(m.num, s, get)) / den) : NaN;
}

// the ends of the metric's range, lowest first (undefined if it has none)
export function bounds(m: Metric, s: string, get: Getter): [number, number] | undefined {
  if (!m.range) return undefined;
  const [a, b] = [m.range.lo, m.range.hi].map((num) => value({ ...m, num, range: undefined }, s, get));
  return Number.isFinite(a) && Number.isFinite(b) ? [Math.min(a, b), Math.max(a, b)] : undefined;
}

// "59 %" with its range as " (55–62)", rounded like the value, when there is one and its ends differ
export function fmtRange(m: Metric, s: string, get: Getter): string {
  const v = value(m, s, get), r = bounds(m, s, get);
  if (!r || !Number.isFinite(v)) return fmt(m, v);
  const unit = m.unit === "%" ? " %" : m.unit, n = (x: number) => fmt(m, x).replace(unit, "");
  const [lo, hi] = r.map(n);
  return lo === hi ? fmt(m, v) : `${fmt(m, v)} <span class="rng">(${lo}–${hi})</span>`;
}

// getter on a stats record; suffix "_u" / "_r": JMP's urban / rural fields (national definitions)
export const getter = (stats: Record<string, number>, suffix = ""): Getter => (f) => stats[`${f}${suffix}`] ?? 0;

export const scenarioOf = (layer: Layer, chosen?: string) => chosen ?? Object.keys(layer.scenarios ?? { "": "" })[0];
// the scenario a metric's heading names: a data layer's always (which hazard), a model's unless it is the first
// (estimated); none for a metric that does not vary with it
export const scenarioName = (layer: Layer, m: Metric, s: string) => {
  const n = layer.scenarios?.[s];
  if (!n || !(m.num ?? []).some((t) => t.includes("{s}"))) return "";
  return layer.kind === "data" || s !== scenarioOf(layer) ? ` (${n.toLowerCase()})` : "";
};
export const metricOf = (layer: Layer, id?: string) => layer.metrics.find((m) => m.id === id) ?? layer.metrics[0];

// MapLibre expression of the metric on a hexagon's properties (zeros are omitted from the tiles)
export function expr(m: Metric, s: string): ExpressionSpecification {
  const terms = (ts: string[]): ExpressionSpecification =>
    ["+", 0, ...ts.map((t): ExpressionSpecification => ["*", sign(t), ["coalesce", ["get", field(t, s)], 0]])] as ExpressionSpecification;
  const ratio: ExpressionSpecification = ["*", m.scale, ["/", terms(m.num), terms(m.den)]];
  return ["case", [">", terms(m.den), 0], m.max === undefined ? ratio : ["min", m.max, ratio], NONE];
}

export const stateValue: ExpressionSpecification = ["coalesce", ["feature-state", "v"], NONE];

export function color(m: Metric, v: ExpressionSpecification): ExpressionSpecification {
  const stops = m.stops.flatMap((x, i) => [x, RAMPS[m.ramp][i]]);
  return ["case", ["<=", v, NONE / 2], "rgba(0,0,0,0)", ["interpolate", ["linear"], v, ...stops] as ExpressionSpecification];
}

export function fmt(m: Metric, v: number): string {
  if (!Number.isFinite(v)) return "–";
  const digits = Math.abs(v) >= 100 || m.unit === "%" || m.unit === " pp" ? 0 : Math.abs(v) >= 10 ? 1 : 2;
  const sgn = m.ramp === "div" && m.unit === " pp" && v > 0 ? "+" : "";
  return `${sgn}${v.toLocaleString("en", { maximumFractionDigits: digits, minimumFractionDigits: 0 })}${m.unit === "%" ? " %" : m.unit}`;
}

export const tick = (m: Metric, x: number) => (x >= 1000 ? `${x / 1000}k` : `${x}`) + (m.unit === "%" ? "%" : "");
